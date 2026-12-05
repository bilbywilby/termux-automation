#!/usr/bin/env python3
import json, datetime, subprocess

def capture_system_stats():
    """Simple stats to track over time"""
    stats = {
        "timestamp": datetime.datetime.utcnow().isoformat() + "Z",
        "host": subprocess.getoutput("uname -n"),
        "uptime": subprocess.getoutput("uptime -p"),
        "memory_available_mb": int(subprocess.getoutput("free -m | awk '/Mem:/ {print $7}'))
    }
    return stats

def save_and_commit(stats):
    """Save to JSON and prepare git commit"""
    with open("stats-log.json", "a") as f:
        f.write(json.dumps(stats) + "\n")
    
    subprocess.run(["git", "add", "stats-log.json"])
    subprocess.run(["git", "commit", "-m", f"Daily stats: {stats['timestamp'][:10]}"])
    subprocess.run(["git", "push"])

if __name__ == "__main__":
    stats = capture_system_stats()
    save_and_commit(stats)
    print(f"Logged stats at {stats['timestamp']}")
