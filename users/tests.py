from django.test import TestCase, RequestFactory
from rest_framework.test import APIClient

from residents.models import ResidentProfile
from users.models import User
from users.permissions import IsAdminOrManager, IsOwnerResident


def make_user(username, role=User.Role.RESIDENT, **kw):
    return User.objects.create_user(email=f"{username}@x.com", username=username,
                                    password="pass12345!", role=role, **kw)


class AuthTests(TestCase):
    def test_login_returns_tokens(self):
        make_user("bob")
        r = APIClient().post('/api/auth/token/', {'username': 'bob', 'password': 'pass12345!'})
        self.assertEqual(r.status_code, 200)
        self.assertIn('access', r.data)
        self.assertIn('refresh', r.data)

    def test_bad_credentials_401(self):
        make_user("bob")
        r = APIClient().post('/api/auth/token/', {'username': 'bob', 'password': 'wrong'})
        self.assertEqual(r.status_code, 401)

    def test_refresh(self):
        make_user("bob")
        c = APIClient()
        tokens = c.post('/api/auth/token/', {'username': 'bob', 'password': 'pass12345!'}).data
        r = c.post('/api/auth/token/refresh/', {'refresh': tokens['refresh']})
        self.assertEqual(r.status_code, 200)

    def test_api_requires_auth(self):
        self.assertEqual(APIClient().get('/api/zones/').status_code, 401)


class PermissionTests(TestCase):
    def setUp(self):
        self.rf = RequestFactory()

    def _req(self, user):
        req = self.rf.get('/')
        req.user = user
        return req

    def test_role_default_and_superuser(self):
        self.assertEqual(make_user("r").role, User.Role.RESIDENT)
        su = User.objects.create_superuser(email="a@x.com", username="a", password="x")
        self.assertEqual(su.role, User.Role.ADMIN)

    def test_is_admin_or_manager(self):
        perm = IsAdminOrManager()
        self.assertTrue(perm.has_permission(self._req(make_user("m", User.Role.ESTATE_MANAGER)), None))
        self.assertTrue(perm.has_permission(self._req(make_user("a", User.Role.ADMIN)), None))
        self.assertFalse(perm.has_permission(self._req(make_user("r")), None))

    def test_is_owner_resident(self):
        owner = make_user("own")
        other = make_user("oth")
        profile = ResidentProfile.objects.create(full_name="O", phone_number="1", user=owner)
        ResidentProfile.objects.create(full_name="X", phone_number="2", user=other)
        perm = IsOwnerResident()
        self.assertTrue(perm.has_object_permission(self._req(owner), None, profile))
        self.assertFalse(perm.has_object_permission(self._req(other), None, profile))
        manager = make_user("m", User.Role.ESTATE_MANAGER)
        self.assertTrue(perm.has_object_permission(self._req(manager), None, profile))
