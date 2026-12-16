"""Launch one scraper agent per year from 1996-2026.

Each year gets its own process that scrapes all outlets for that year.
Articles go to queue shards, consumed by db_queue.py.
"""

import subprocess
import os
import sys
import time
import signal

YEARS = list(range(1996, 2027))  # 1996-2026 = 31 years
LOG_DIR = "data/logs"
SCRIPT = "scrape_year.py"

def launch():
    os.makedirs(LOG_DIR, exist_ok=True)

    processes = []
    for year in YEARS:
        log_path = os.path.join(LOG_DIR, f"year_{year}.log")
        log_file = open(log_path, "w")

        proc = subprocess.Popen(
            [sys.executable, SCRIPT, str(year)],
            stdout=log_file,
            stderr=subprocess.STDOUT,
            cwd=os.path.dirname(os.path.abspath(__file__)),
            preexec_fn=os.setsid,
        )
        processes.append((year, proc, log_file))
        print(f"Launched year {year} (PID: {proc.pid})")
        time.sleep(0.2)  # Stagger launches slightly

    print(f"\n{len(processes)} year scrapers launched")
    print("Articles are being written to queue shards.")
    print("Run 'python3 db_queue.py' to consume the queue into the database.")
    print("\nPress Ctrl+C to stop all scrapers.")

    try:
        while True:
            # Check for completed processes
            for i, (year, proc, log_file) in enumerate(processes):
                if proc.poll() is not None:
                    log_file.close()
                    # Restart completed scrapers
                    log_path = os.path.join(LOG_DIR, f"year_{year}.log")
                    log_file = open(log_path, "a")
                    proc = subprocess.Popen(
                        [sys.executable, SCRIPT, str(year)],
                        stdout=log_file,
                        stderr=subprocess.STDOUT,
                        cwd=os.path.dirname(os.path.abspath(__file__)),
                        preexec_fn=os.setsid,
                    )
                    processes[i] = (year, proc, log_file)
                    print(f"Restarted year {year} (PID: {proc.pid})")

            time.sleep(30)
    except KeyboardInterrupt:
        print("\nStopping all scrapers...")
        for year, proc, log_file in processes:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            except:
                pass
            log_file.close()
        print("All scrapers stopped.")


if __name__ == "__main__":
    launch()
