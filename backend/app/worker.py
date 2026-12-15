import logging

from app.jobs.scheduler import DynamicJobScheduler

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

if __name__ == "__main__":
    DynamicJobScheduler().start()
