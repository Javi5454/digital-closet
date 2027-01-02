from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse


class LoginLogTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("private-name", password="test-password")

    def log_in(self, password):
        data = {"username": "private-name", "password": password}
        return self.client.post(reverse("login"), data)

    def test_login_is_logged_without_name_or_password(self):
        with self.assertLogs("accounts", "INFO") as logs:
            self.log_in("test-password")
        message = f"INFO:accounts.signals:User {self.user.pk} logged in"
        self.assertEqual(logs.output, [message])

    def test_failed_login_is_logged_without_what_was_typed(self):
        with self.assertLogs("accounts", "INFO") as logs:
            self.log_in("wrong-password")
        self.assertEqual(logs.output, ["WARNING:accounts.signals:A login failed"])

    def test_logout_is_logged(self):
        self.client.force_login(self.user)
        with self.assertLogs("accounts", "INFO") as logs:
            self.client.post(reverse("logout"))
        self.assertEqual(logs.output, [f"INFO:accounts.signals:User {self.user.pk} logged out"])
