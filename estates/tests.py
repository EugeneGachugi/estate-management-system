from django.test import TestCase

# Create your tests here.
from decimal import Decimal

from rest_framework.test import APIClient

from estates.models import Zone, Estate, HouseUnit
from residents.models import ResidentProfile
from users.models import User


class EstatesApiTests(TestCase):
    def setUp(self):
        zone = Zone.objects.create(name="Z")
        self.estate = Estate.objects.create(zone=zone, name="E")
        self.unit1 = HouseUnit.objects.create(estate=self.estate, house_number="1",
                                              mpesa_account_reference="R1", service_charge=Decimal("100"))
        self.unit2 = HouseUnit.objects.create(estate=self.estate, house_number="2",
                                              mpesa_account_reference="R2", service_charge=Decimal("100"))
        self.manager = User.objects.create_user("m@x.com", "m", "pw12345!!", role=User.Role.ESTATE_MANAGER)
        ru = User.objects.create_user("r@x.com", "r", "pw12345!!")
        ResidentProfile.objects.create(full_name="R", phone_number="1", user=ru, current_unit=self.unit1)
        self.resident = ru

    def client_for(self, user):
        c = APIClient()
        c.force_authenticate(user)
        return c

    def test_manager_lists_all_units_and_writes(self):
        c = self.client_for(self.manager)
        self.assertEqual(c.get('/api/units/').data['count'], 2)
        r = c.post('/api/units/', {'estate': self.estate.pk, 'house_number': '3',
                                   'mpesa_account_reference': 'R3', 'service_charge': '50.00'})
        self.assertEqual(r.status_code, 201)

    def test_resident_sees_only_own_unit_read_only(self):
        c = self.client_for(self.resident)
        data = c.get('/api/units/').data
        self.assertEqual(data['count'], 1)
        self.assertEqual(data['results'][0]['house_number'], '1')
        self.assertEqual(c.get(f'/api/units/{self.unit2.pk}/').status_code, 404)
        self.assertEqual(c.post('/api/zones/', {'name': 'New'}).status_code, 403)
        self.assertEqual(c.delete(f'/api/units/{self.unit1.pk}/').status_code, 403)

    def test_resident_without_unit_sees_nothing(self):
        u = User.objects.create_user("n@x.com", "n", "pw12345!!")
        self.assertEqual(self.client_for(u).get('/api/estates/').data['count'], 0)
