import logging

from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.dispatch import receiver

logger = logging.getLogger(__name__)


@receiver(user_logged_in)
def log_login(sender, user, **kwargs):
    logger.info("User %s logged in", user.pk)


@receiver(user_logged_out)
def log_logout(sender, user, **kwargs):
    if user is not None:  # The session had already ended
        logger.info("User %s logged out", user.pk)


@receiver(user_login_failed)
def log_failed_login(sender, **kwargs):
    # Never log what was typed: people sometimes write the password in the name field
    logger.warning("A login failed")
