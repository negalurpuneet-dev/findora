from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import authenticate
from django.contrib.auth.models import User
from django.core.management import call_command, CommandError
from django.test import TestCase, override_settings

from .models import Booking, Category, Profile, ProviderProfile, Review, ServiceListing
from .management.commands.seed_phase3_demo import DEFAULT_PASSWORD


class PhaseThreeDemoSeedTests(TestCase):
    def test_seed_is_idempotent_and_does_not_reset_demo_passwords(self):
        with override_settings(DEBUG=True):
            call_command('seed_phase3_demo', verbosity=0)

            customer = User.objects.get(username='phase3_demo_customer1')
            customer.set_password('Changed-demo-password-2026!')
            customer.save(update_fields=['password'])
            call_command('seed_phase3_demo', verbosity=0)

        self.assertEqual(Profile.objects.filter(is_demo=True, role=Profile.Role.CUSTOMER).count(), 3)
        self.assertEqual(ProviderProfile.objects.filter(is_demo=True).count(), 3)
        self.assertEqual(ServiceListing.objects.filter(is_demo=True).count(), 3)
        self.assertEqual(Booking.objects.filter(is_demo=True).count(), 4)
        self.assertEqual(Review.objects.filter(is_demo=True).count(), 1)
        self.assertEqual(Category.objects.filter(name__in=('Electrician', 'Plumber', 'Carpenter')).count(), 3)
        self.assertTrue(customer.check_password('Changed-demo-password-2026!'))
        self.assertEqual(
            authenticate(username='phase3_demo_admin', password=DEFAULT_PASSWORD).is_superuser,
            True,
        )
        self.assertEqual(
            set(Booking.objects.filter(is_demo=True).values_list('status', flat=True)),
            {
                Booking.Status.PENDING,
                Booking.Status.ACCEPTED,
                Booking.Status.IN_PROGRESS,
                Booking.Status.COMPLETED,
            },
        )

    def test_reserved_real_account_collision_rolls_back_without_password_changes(self):
        existing = User.objects.create_user(
            username='phase3_demo_customer1',
            email='existing@example.com',
            password='Original-user-password-2026!',
        )
        original_password = existing.password
        original_category_count = Category.objects.count()

        with override_settings(DEBUG=True):
            with self.assertRaisesRegex(CommandError, 'Refusing to modify'):
                call_command('seed_phase3_demo', verbosity=0)

        existing.refresh_from_db()
        self.assertEqual(existing.password, original_password)
        self.assertEqual(User.objects.count(), 1)
        self.assertEqual(Category.objects.count(), original_category_count)

    def test_seed_refuses_production_defaults(self):
        with override_settings(DEBUG=False):
            with self.assertRaisesRegex(CommandError, 'Refusing to seed'):
                call_command('seed_phase3_demo', verbosity=0)
        self.assertFalse(User.objects.filter(username__startswith='phase3_demo_').exists())

    def test_seed_refuses_non_local_databases_without_explicit_confirmation(self):
        with patch.dict(settings.DATABASES['default'], {'HOST': 'database.example.invalid'}):
            with self.assertRaisesRegex(CommandError, 'Refusing to seed'):
                call_command('seed_phase3_demo', verbosity=0)
        self.assertFalse(User.objects.filter(username__startswith='phase3_demo_').exists())
