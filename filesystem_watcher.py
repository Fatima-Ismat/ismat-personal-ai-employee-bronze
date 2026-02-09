from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler
from pathlib import Path
import shutil
import time
from datetime import datetime

class DropFolderHandler(FileSystemEventHandler):
    def __init__(self, vault_path: str):
        self.needs_action = Path(vault_path) / 'Needs_Action'
        self.inbox = Path(vault_path) / 'Inbox'
        
    def on_created(self, event):
        if event.is_directory:
            return
            
        source = Path(event.src_path)
        print(f"New file detected: {source.name}")
        
        # Copy to Needs_Action
        dest = self.needs_action / f'FILE_{source.name}'
        shutil.copy2(source, dest)
        
        # Create metadata file
        self.create_metadata(source, dest)
        print(f"File processed: {source.name}")
        
    def create_metadata(self, source: Path, dest: Path):
        meta_path = dest.with_suffix('.md')
        content = f"""---
type: file_drop
original_name: {source.name}
size: {source.stat().st_size}
received: {datetime.now().isoformat()}
status: pending
---

## File Details
- **Original Name:** {source.name}
- **Size:** {source.stat().st_size} bytes
- **Received:** {datetime.now().strftime('%Y-%m-%d %H:%M')}

## Actions Needed
- [ ] Review file
- [ ] Process content
- [ ] Move to /Done when complete
"""
        meta_path.write_text(content, encoding='utf-8')

def start_watcher(vault_path: str):
    inbox_path = Path(vault_path) / 'Inbox'
    event_handler = DropFolderHandler(vault_path)
    observer = Observer()
    observer.schedule(event_handler, str(inbox_path), recursive=False)
    observer.start()
    
    print(f"Watching folder: {inbox_path}")
    print("Drop files in /Inbox to trigger AI processing")
    
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        observer.stop()
        print("Watcher stopped")
    observer.join()

if __name__ == "__main__":
    # Apna vault path yahan set karo
    VAULT_PATH = "D:\\AI_Employee_Vault"
    
    start_watcher(VAULT_PATH)