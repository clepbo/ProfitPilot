from celery import shared_task


@shared_task(name="core.ping")
def ping() -> str:
    """Smallest possible task: proves the worker is consuming the queue."""
    return "pong"
