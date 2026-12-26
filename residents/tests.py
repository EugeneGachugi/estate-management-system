from django.test import TestCase

from estates.models import Zone, Estate, HouseUnit
from residents.models import ResidentProfile


class ResidentProfileStrTests(TestCase):
    def test_str_unassigned(self):
        r = ResidentProfile.objects.create(full_name="Jane Doe", phone_number="254700000001")
        self.assertEqual(str(r), "Jane Doe (Unassigned)")

    def test_str_assigned(self):
        zone = Zone.objects.create(name="Z1")
        estate = Estate.objects.create(zone=zone, name="E1")
        unit = HouseUnit.objects.create(estate=estate, house_number="A5",
                                        mpesa_account_reference="A5REF", service_charge="1000.00")
        r = ResidentProfile.objects.create(full_name="Jane Doe", phone_number="254700000001", current_unit=unit)
        self.assertEqual(str(r), "Jane Doe (A5)")


from rest_framework.test import APIClient
from users.models import User


class ResidentsApiTests(TestCase):
    def setUp(self):
        self.manager = User.objects.create_user("m@x.com", "m", "pw12345!!", role=User.Role.ADMIN)
        self.u1 = User.objects.create_user("a@x.com", "a", "pw12345!!")
        self.u2 = User.objects.create_user("b@x.com", "b", "pw12345!!")
        self.p1 = ResidentProfile.objects.create(full_name="A", phone_number="1", user=self.u1)
        self.p2 = ResidentProfile.objects.create(full_name="B", phone_number="2", user=self.u2)

    def client_for(self, user):
        c = APIClient()
        c.force_authenticate(user)
        return c

    def test_manager_crud(self):
        c = self.client_for(self.manager)
        self.assertEqual(c.get('/api/residents/').data['count'], 2)
        r = c.post('/api/residents/', {'full_name': 'C', 'phone_number': '3'})
        self.assertEqual(r.status_code, 201)
        self.assertEqual(c.patch(f"/api/residents/{r.data['id']}/", {'full_name': 'D'}).status_code, 200)
        self.assertEqual(c.delete(f"/api/residents/{r.data['id']}/").status_code, 204)

    def test_resident_sees_only_self(self):
        c = self.client_for(self.u1)
        data = c.get('/api/residents/').data
        self.assertEqual(data['count'], 1)
        self.assertEqual(c.get(f'/api/residents/{self.p1.pk}/').status_code, 200)
        self.assertEqual(c.get(f'/api/residents/{self.p2.pk}/').status_code, 404)

    def test_resident_cannot_write(self):
        c = self.client_for(self.u1)
        self.assertEqual(c.post('/api/residents/', {'full_name': 'X', 'phone_number': '9'}).status_code, 403)
        self.assertEqual(c.patch(f'/api/residents/{self.p1.pk}/', {'full_name': 'X'}).status_code, 403)
