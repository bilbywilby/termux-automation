import schedule, time, subprocess

def job():
    subprocess.run(["python3", "daily-log.py"])

schedule.every().day.at("09:00").do(job)

while True:
    schedule.run_pending()
    time.sleep(60)
