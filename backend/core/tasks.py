from celery import shared_task


@shared_task(name="core.ping")
def ping() -> str:
    """Smallest possible task: proves the worker is consuming the queue."""
    return "pong"


@shared_task(name="core.send_email", autoretry_for=(OSError,), retry_backoff=True, max_retries=5)
def send_email(to: str, subject: str, text: str, html: str) -> None:
    """Deliver an already-rendered email (EMAIL_DELIVERY=celery)."""
    from core.accounts.emails import deliver

    deliver(to, subject, text, html)
