from django.conf import settings
from django.test import SimpleTestCase


class SettingsSmokeTests(SimpleTestCase):
    def test_drf_and_cors_installed(self):
        self.assertIn('rest_framework', settings.INSTALLED_APPS)
        self.assertIn('corsheaders', settings.INSTALLED_APPS)
        self.assertIn('corsheaders.middleware.CorsMiddleware', settings.MIDDLEWARE)

    def test_drf_defaults(self):
        rf = settings.REST_FRAMEWORK
        self.assertIn('rest_framework_simplejwt.authentication.JWTAuthentication',
                      rf['DEFAULT_AUTHENTICATION_CLASSES'])
        self.assertIn('rest_framework.permissions.IsAuthenticated', rf['DEFAULT_PERMISSION_CLASSES'])
        self.assertIn('DEFAULT_PAGINATION_CLASS', rf)

    def test_missing_secret_key_fails_when_not_debug(self):
        import os, subprocess, sys
        env = {k: v for k, v in os.environ.items() if k not in ('SECRET_KEY', 'DEBUG')}
        env['DEBUG'] = 'False'
        env['SECRET_KEY'] = ''
        env['DJANGO_SETTINGS_MODULE'] = 'EMS.settings'
        # .env supplies no SECRET_KEY; load_dotenv does not override DEBUG already set.
        code = "import django.conf; django.conf.settings.SECRET_KEY"
        r = subprocess.run([sys.executable, '-c', code], env=env, capture_output=True, text=True,
                           cwd=str(settings.BASE_DIR))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('SECRET_KEY', r.stderr)

    def test_cors_allows_frontend_dev_port(self):
        self.assertIn('http://localhost:8080', settings.CORS_ALLOWED_ORIGINS)
