"""
AI Employee Vault - Automated Task Processor
Processes pending tasks from Needs_Action folder, applies Company Handbook rules,
and updates the Dashboard.
"""

from pathlib import Path
from datetime import datetime
import re
import shutil


def load_known_contacts(vault_path: str) -> set[str]:
    """Load known/trusted contacts from Company_Handbook.md or a contacts file."""
    known = set()

    # Check for a known_contacts.txt file
    contacts_file = Path(vault_path) / 'known_contacts.txt'
    if contacts_file.exists():
        for line in contacts_file.read_text(encoding='utf-8').splitlines():
            email = line.strip().lower()
            if email and not email.startswith('#'):
                known.add(email)

    return known


def scan_pending_tasks(vault_path: str) -> list[dict]:
    """Scan Needs_Action/ for pending task files (FILE_*.md and EMAIL_*.md)."""
    needs_action = Path(vault_path) / 'Needs_Action'
    tasks = []

    if not needs_action.exists():
        return tasks

    # Scan for both FILE_*.md and EMAIL_*.md
    for pattern in ['FILE_*.md', 'EMAIL_*.md']:
        for meta_file in needs_action.glob(pattern):
            content = meta_file.read_text(encoding='utf-8')
            metadata = parse_frontmatter(content)

            if metadata.get('status') == 'pending':
                # Find associated content file (for FILE_ tasks)
                content_file = None
                if meta_file.name.startswith('FILE_'):
                    possible_content = list(needs_action.glob(f"{meta_file.stem}.*"))
                    for f in possible_content:
                        if f.suffix != '.md':
                            content_file = f
                            break

                tasks.append({
                    'meta_file': meta_file,
                    'content_file': content_file,
                    'metadata': metadata,
                    'meta_content': content
                })

    return tasks


def parse_frontmatter(content: str) -> dict:
    """Parse YAML frontmatter from markdown content."""
    metadata = {}

    if content.startswith('---'):
        parts = content.split('---', 2)
        if len(parts) >= 3:
            frontmatter = parts[1].strip()
            for line in frontmatter.split('\n'):
                if ':' in line:
                    key, value = line.split(':', 1)
                    metadata[key.strip()] = value.strip()

    return metadata


def check_approval_required(task_metadata: dict, file_content: str | None, known_contacts: set[str] = None) -> tuple[bool, str]:
    """
    Apply Company Handbook rules to determine if approval is needed.

    Rules:
    - Payments over $100 → needs approval
    - Emails to/from new contacts → needs approval
    - Social media posts → needs approval

    Returns (needs_approval: bool, reason: str)
    """
    reasons = []
    known_contacts = known_contacts or set()

    # Check task type
    task_type = task_metadata.get('type', '').lower()

    # Check for social media posts
    if 'social' in task_type or 'post' in task_type:
        reasons.append("Social media post requires approval")

    # Check for emails from unknown contacts
    if task_type == 'email':
        sender_email = task_metadata.get('sender_email', '').lower()
        if sender_email and sender_email not in known_contacts:
            reasons.append(f"Email from new contact: {sender_email}")

    # Check file content for payment amounts
    if file_content:
        content_lower = file_content.lower()

        # Check for social media indicators
        if any(term in content_lower for term in ['tweet', 'post', 'facebook', 'twitter', 'instagram', 'linkedin']):
            reasons.append("Content appears to be social media related")

        # Check for payment amounts over $100
        payment_patterns = [
            r'\$(\d+(?:,\d{3})*(?:\.\d{2})?)',  # $100.00 or $1,000
            r'(\d+(?:,\d{3})*(?:\.\d{2})?)\s*(?:dollars?|USD)',  # 100 dollars
            r'payment[:\s]+\$?(\d+(?:,\d{3})*(?:\.\d{2})?)',  # payment: $100
            r'amount[:\s]+\$?(\d+(?:,\d{3})*(?:\.\d{2})?)',  # amount: $100
        ]

        for pattern in payment_patterns:
            matches = re.findall(pattern, content_lower, re.IGNORECASE)
            for match in matches:
                # Remove commas and convert to float
                amount = float(match.replace(',', ''))
                if amount > 100:
                    reasons.append(f"Payment of ${amount:.2f} exceeds $100 limit")
                    break
            if reasons and 'Payment' in reasons[-1]:
                break

    if reasons:
        return True, "; ".join(reasons)

    return False, ""


def process_task(vault_path: str, task: dict, known_contacts: set[str] = None) -> dict:
    """
    Process a single task.

    - Read metadata and content file
    - Check approval requirements
    - If approved/no approval needed: Move to Done/, update status
    - If needs approval: Flag for human review (keep in Needs_Action)

    Returns dict with processing result.
    """
    vault = Path(vault_path)
    done_folder = vault / 'Done'
    done_folder.mkdir(exist_ok=True)

    meta_file = task['meta_file']
    content_file = task['content_file']
    metadata = task['metadata']

    # Read content file if it exists (for FILE_ tasks)
    file_content = None
    if content_file and content_file.exists():
        try:
            file_content = content_file.read_text(encoding='utf-8')
        except UnicodeDecodeError:
            # Binary file - can't read as text
            file_content = None

    # For EMAIL_ tasks, use the meta_content as file_content for payment detection
    if metadata.get('type') == 'email' and not file_content:
        file_content = task['meta_content']

    # Check approval requirements
    needs_approval, reason = check_approval_required(metadata, file_content, known_contacts)

    # Determine task name based on type
    if metadata.get('type') == 'email':
        task_name = metadata.get('subject', meta_file.stem)
    else:
        task_name = metadata.get('original_name', meta_file.stem)

    result = {
        'task_name': task_name,
        'task_type': metadata.get('type', 'file'),
        'meta_file': meta_file,
        'content_file': content_file,
        'needs_approval': needs_approval,
        'reason': reason,
        'status': 'pending_approval' if needs_approval else 'completed'
    }

    if needs_approval:
        # Flag for human review - update metadata to show it needs approval
        flag_for_approval(meta_file, task['meta_content'], reason)
        result['action'] = 'flagged_for_approval'
    else:
        # Move to Done folder
        move_to_done(meta_file, content_file, done_folder, task['meta_content'])
        result['action'] = 'moved_to_done'

    return result


def flag_for_approval(meta_file: Path, meta_content: str, reason: str):
    """Update metadata file to flag it as needing approval."""
    today = datetime.now().strftime('%Y-%m-%d')

    # Update frontmatter
    if 'status: pending' in meta_content:
        meta_content = meta_content.replace('status: pending', 'status: pending_approval')

    # Add approval_required field to frontmatter
    if '---' in meta_content:
        parts = meta_content.split('---', 2)
        if len(parts) >= 3:
            frontmatter = parts[1]
            if 'approval_required:' not in frontmatter:
                frontmatter = frontmatter.rstrip() + f'\napproval_required: true\napproval_reason: {reason}\nflagged_date: {today}\n'
            meta_content = f'---{frontmatter}---{parts[2]}'

    # Add approval notice to content
    if '## Actions Needed' in meta_content:
        meta_content = meta_content.replace(
            '## Actions Needed',
            f'## APPROVAL REQUIRED\n**Reason:** {reason}\n\n## Actions Needed'
        )

    meta_file.write_text(meta_content, encoding='utf-8')


def move_to_done(meta_file: Path, content_file: Path | None, done_folder: Path, meta_content: str):
    """Move files to Done folder and update metadata."""
    today = datetime.now().strftime('%Y-%m-%d')

    # Update metadata content
    meta_content = meta_content.replace('status: pending', 'status: completed')

    # Add completed date to frontmatter
    if '---' in meta_content:
        parts = meta_content.split('---', 2)
        if len(parts) >= 3:
            frontmatter = parts[1]
            if 'completed:' not in frontmatter:
                frontmatter = frontmatter.rstrip() + f'\ncompleted: {today}\n'
            meta_content = f'---{frontmatter}---{parts[2]}'

    # Update action items
    meta_content = meta_content.replace('## Actions Needed', '## Actions Completed')
    meta_content = meta_content.replace('- [ ]', '- [x]')

    # Write updated metadata to Done folder
    done_meta = done_folder / meta_file.name
    done_meta.write_text(meta_content, encoding='utf-8')

    # Move content file if it exists
    if content_file and content_file.exists():
        done_content = done_folder / content_file.name
        shutil.move(str(content_file), str(done_content))

    # Remove original metadata file
    meta_file.unlink()


def update_dashboard(vault_path: str, processed_tasks: list[dict]):
    """
    Update Dashboard.md with:
    - Last Activity timestamp
    - Recent Activity entries
    - Pending task count
    """
    dashboard_path = Path(vault_path) / 'Dashboard.md'

    if not dashboard_path.exists():
        return

    content = dashboard_path.read_text(encoding='utf-8')
    today = datetime.now().strftime('%Y-%m-%d')

    # Count pending approvals
    needs_action = Path(vault_path) / 'Needs_Action'
    pending_count = 0
    pending_approvals = 0

    if needs_action.exists():
        for pattern in ['FILE_*.md', 'EMAIL_*.md']:
            for meta_file in needs_action.glob(pattern):
                meta_content = meta_file.read_text(encoding='utf-8')
                if 'status: pending_approval' in meta_content:
                    pending_approvals += 1
                elif 'status: pending' in meta_content:
                    pending_count += 1

    # Update Quick Stats
    content = re.sub(
        r'\*\*Pending Tasks:\*\* \d+',
        f'**Pending Tasks:** {pending_count}',
        content
    )
    content = re.sub(
        r'\*\*Pending Approvals:\*\* \d+',
        f'**Pending Approvals:** {pending_approvals}',
        content
    )
    content = re.sub(
        r'\*\*Last Activity:\*\* [\d-]+',
        f'**Last Activity:** {today}',
        content
    )

    # Update frontmatter last_updated
    content = re.sub(
        r'last_updated: [\d-]+',
        f'last_updated: {today}',
        content
    )

    # Add new activity entries
    if processed_tasks:
        activity_entries = []
        for task in processed_tasks:
            task_name = task['task_name']
            if task['action'] == 'moved_to_done':
                activity_entries.append(f"- **{today}** - Processed: {task_name} - Moved to Done")
            elif task['action'] == 'flagged_for_approval':
                activity_entries.append(f"- **{today}** - Flagged for approval: {task_name} ({task['reason']})")

        if activity_entries:
            new_activities = '\n'.join(activity_entries)
            # Insert after "## Recent Activity" header
            content = re.sub(
                r'(## Recent Activity\n)',
                f'\\1{new_activities}\n',
                content
            )

    dashboard_path.write_text(content, encoding='utf-8')


def main():
    """Main entry point for task processing."""
    vault_path = "D:\\AI_Employee_Vault"

    print("AI Employee Vault - Task Processor")
    print("=" * 40)

    # Ensure Done folder exists
    done_folder = Path(vault_path) / 'Done'
    done_folder.mkdir(exist_ok=True)

    # Load known contacts for email approval checks
    known_contacts = load_known_contacts(vault_path)
    if known_contacts:
        print(f"Loaded {len(known_contacts)} known contact(s)")

    # Scan for pending tasks
    print("\nScanning for pending tasks...")
    tasks = scan_pending_tasks(vault_path)

    if not tasks:
        print("No pending tasks found.")
        update_dashboard(vault_path, [])
        return

    print(f"Found {len(tasks)} pending task(s)")

    # Process each task
    processed = []
    for task in tasks:
        task_type = task['metadata'].get('type', 'file')
        if task_type == 'email':
            task_name = task['metadata'].get('subject', task['meta_file'].stem)
        else:
            task_name = task['metadata'].get('original_name', task['meta_file'].stem)
        print(f"\nProcessing [{task_type}]: {task_name}")

        result = process_task(vault_path, task, known_contacts)
        processed.append(result)

        if result['action'] == 'moved_to_done':
            print(f"  -> Completed and moved to Done/")
        elif result['action'] == 'flagged_for_approval':
            print(f"  -> Flagged for approval: {result['reason']}")

    # Update dashboard
    print("\nUpdating Dashboard...")
    update_dashboard(vault_path, processed)

    # Print summary
    print("\n" + "=" * 40)
    print("Summary:")
    completed = sum(1 for p in processed if p['action'] == 'moved_to_done')
    flagged = sum(1 for p in processed if p['action'] == 'flagged_for_approval')
    print(f"  Completed: {completed}")
    print(f"  Flagged for approval: {flagged}")
    print("=" * 40)


if __name__ == "__main__":
    main()
