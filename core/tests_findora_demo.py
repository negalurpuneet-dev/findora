import csv
import tempfile
from pathlib import Path

from django.contrib.auth import authenticate
from django.contrib.auth.models import Group, User
from django.core.management import call_command, CommandError
from django.test import TestCase
from django.urls import reverse

from .management.commands.seed_findora_demo import DEMO_STAFF_GROUP
from .models import (
    Booking,
    Category,
    Profile,
    ProviderProfile,
    Review,
    ServiceListing,
    TeamAdminAccount,
)


class FindoraDemoSeedTests(TestCase):
    def test_seed_is_idempotent_and_demo_accounts_can_log_in(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            csv_path = Path(temporary_directory) / 'findora_demo_credentials.csv'
            call_command('seed_findora_demo', csv_path=str(csv_path), verbosity=0)
            call_command('seed_findora_demo', csv_path=str(csv_path), verbosity=0)

            customers = User.objects.filter(
                username__startswith='findora_demo_customer_',
                profile__role=Profile.Role.CUSTOMER,
                profile__is_demo=True,
            )
            providers = User.objects.filter(
                username__startswith='findora_demo_provider_',
                profile__role=Profile.Role.PROVIDER,
                profile__is_demo=True,
            )
            staff = User.objects.filter(
                username__startswith='findora_demo_staff_',
                groups__name=DEMO_STAFF_GROUP,
                team_admin_account__isnull=False,
            ).distinct()
            self.assertEqual(customers.count(), 10)
            self.assertEqual(providers.count(), 10)
            self.assertEqual(staff.count(), 10)
            self.assertFalse(staff.filter(is_superuser=True).exists())
            self.assertEqual(TeamAdminAccount.objects.filter(user__in=staff).count(), 10)
            self.assertEqual(ProviderProfile.objects.filter(is_demo=True).count(), 10)
            self.assertEqual(ServiceListing.objects.filter(is_demo=True).count(), 10)
            self.assertEqual(Booking.objects.filter(is_demo=True).count(), 10)
            self.assertEqual(Review.objects.filter(is_demo=True).count(), 10)
            self.assertEqual(Category.objects.filter(name='Home Maintenance').count(), 1)

            customer = customers.get(username='findora_demo_customer_01')
            provider = providers.get(username='findora_demo_provider_01')
            staff_user = staff.get(username='findora_demo_staff_01')
            for user in (customer, provider, staff_user):
                self.assertTrue(user.check_password('246810'))
                self.assertNotEqual(user.password, '246810')
                self.assertEqual(
                    authenticate(username=user.username, password='246810'),
                    user,
                )
            self.assertEqual(customer.profile.locality, 'Davangere, Karnataka')
            self.assertEqual(
                customer.customer_bookings.get().locality,
                'Davangere, Karnataka',
            )
            self.assertTrue(provider.provider_profile.verified)
            self.assertEqual(
                staff_user.user_permissions.count(),
                1,
            )
            self.assertFalse(Group.objects.get(name=DEMO_STAFF_GROUP).permissions.exists())

            with csv_path.open(encoding='utf-8-sig', newline='') as csv_file:
                credentials = list(csv.DictReader(csv_file))
            self.assertEqual(len(credentials), 30)
            self.assertEqual(
                {row['Role'].split(' - ')[0] for row in credentials},
                {'Customer', 'Provider', 'Staff'},
            )
            self.assertTrue(all(row['Default Password'] == '246810' for row in credentials))

            self.client.force_login(customer)
            self.assertEqual(self.client.get(reverse('staff_dashboard')).status_code, 403)
            response = self.client.post(reverse('login'), {
                'username': customer.username,
                'password': '246810',
            })
            self.assertRedirects(response, reverse('dashboard'))
            self.assertEqual(self.client.get(reverse('dashboard')).status_code, 200)

            response = self.client.post(reverse('login'), {
                'username': provider.username,
                'password': '246810',
            })
            self.assertRedirects(response, reverse('dashboard'))
            self.assertEqual(self.client.get(reverse('dashboard')).status_code, 200)

            response = self.client.post(reverse('staff_login'), {
                'username': staff_user.username,
                'password': '246810',
            })
            self.assertRedirects(response, reverse('staff_dashboard'))
            self.assertEqual(self.client.get(reverse('staff_dashboard')).status_code, 200)

    def test_reserved_real_username_collision_rolls_back_seed(self):
        existing = User.objects.create_user(
            username='findora_demo_customer_01',
            email='real@example.com',
            password='Original-Password-123!',
        )
        original_password = existing.password
        original_category_count = Category.objects.count()
        with tempfile.TemporaryDirectory() as temporary_directory:
            csv_path = Path(temporary_directory) / 'findora_demo_credentials.csv'
            with self.assertRaises(CommandError):
                call_command('seed_findora_demo', csv_path=str(csv_path), verbosity=0)

        existing.refresh_from_db()
        self.assertEqual(existing.password, original_password)
        self.assertEqual(User.objects.count(), 1)
        self.assertEqual(Category.objects.count(), original_category_count)
        self.assertEqual(TeamAdminAccount.objects.count(), 0)
