import os
from datetime import time, timedelta

from django.conf import settings
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from core.models import (
    Booking,
    Category,
    Profile,
    ProviderProfile,
    Review,
    ServiceListing,
)


DEFAULT_PASSWORD = 'Findora-Phase3-Demo!2026'

CUSTOMERS = (
    ('phase3_demo_customer1', 'Aarav', 'Shah', '9876540001', '12 Demo Street'),
    ('phase3_demo_customer2', 'Mira', 'Rao', '9876540002', '24 Sample Avenue'),
    ('phase3_demo_customer3', 'Kabir', 'Das', '9876540003', '36 Practice Road'),
)

PROVIDERS = (
    ('phase3_demo_electrician', 'Ishaan', 'Verma', 'Electrician', '9876541001',
     'Wiring, lighting, switch and fan repairs', 8),
    ('phase3_demo_plumber', 'Tara', 'Nair', 'Plumber', '9876541002',
     'Leak repair, taps, drains and bathroom fittings', 7),
    ('phase3_demo_carpenter', 'Dev', 'Patel', 'Carpenter', '9876541003',
     'Furniture repair, doors, shelving and cabinetry', 10),
)

CATEGORY_DETAILS = {
    'Electrician': 'Electrical repair, lighting and wiring services.',
    'Plumber': 'Plumbing repair and fixture installation.',
    'Carpenter': 'Carpentry and furniture repair services.',
}


class Command(BaseCommand):
    help = 'Create three customers, three providers, an admin, sample bookings and feedback.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--password',
            default=None,
            help='Password for newly created demo accounts (or FINDORA_PHASE3_DEMO_PASSWORD).',
        )
        parser.add_argument(
            '--allow-production',
            action='store_true',
            help='Allow seeding a non-local database; requires an explicitly supplied password.',
        )

    def handle(self, *args, **options):
        if args:
            raise CommandError('This command does not accept positional arguments.')
        supplied_password = options['password'] or os.environ.get('FINDORA_PHASE3_DEMO_PASSWORD')
        password = supplied_password or DEFAULT_PASSWORD
        database_host = (settings.DATABASES['default'].get('HOST') or '').lower()
        local_database = database_host in {'localhost', '127.0.0.1', '::1'}
        requires_explicit_confirmation = not settings.DEBUG or not local_database
        if requires_explicit_confirmation and not options['allow_production']:
            raise CommandError(
                'Refusing to seed a non-local database or a deployment with DEBUG=False. '
                'Use --allow-production only after review and provide a unique password.'
            )
        if requires_explicit_confirmation and not supplied_password:
            raise CommandError(
                'Set a unique --password or FINDORA_PHASE3_DEMO_PASSWORD before seeding a non-local database.'
            )
        if not password:
            raise CommandError('The demo password must not be empty.')

        created = {'customers': 0, 'providers': 0, 'listings': 0, 'bookings': 0, 'reviews': 0}
        try:
            with transaction.atomic():
                categories = self._ensure_categories()
                customers = self._ensure_customers(password, created)
                providers = self._ensure_providers(categories, password, created)
                listings = self._ensure_listings(providers, created)
                self._ensure_admin(password)
                self._ensure_bookings(customers, listings, created)
        except IntegrityError as error:
            raise CommandError(
                'A database uniqueness conflict prevented demo seeding; the transaction was rolled back.'
            ) from error

        self.stdout.write(self.style.SUCCESS('Findora Phase 3 demo data is ready.'))
        self.stdout.write(
            'Demo accounts: 3 customers, 3 service providers, and 1 admin. '
            'Existing account passwords are never changed.'
        )
        self.stdout.write(
            'Created this run: ' + ', '.join(f'{count} {name}' for name, count in created.items())
        )
        self.stdout.write(
            'New demo accounts use the password supplied by --password or '
            'FINDORA_PHASE3_DEMO_PASSWORD (default documented in README.md).'
        )

    @staticmethod
    def _ensure_categories():
        categories = {}
        for name, description in CATEGORY_DETAILS.items():
            category, _ = Category.objects.get_or_create(
                name=name,
                defaults={
                    'description': description,
                    'is_active': True,
                    'is_demo': True,
                },
            )
            if not category.is_active:
                raise CommandError(f'The existing category "{name}" is inactive; it was not changed.')
            categories[name] = category
        return categories

    @staticmethod
    def _get_or_create_demo_user(username, first_name, last_name, phone, role, password, admin=False):
        email = f'{username}@example.com'
        matches = list(User.objects.filter(
            Q(username__iexact=username) | Q(email__iexact=email),
        )[:2])
        if len(matches) > 1:
            raise CommandError(f'Reserved demo identity "{username}" conflicts with existing accounts.')
        if matches:
            user = matches[0]
            profile = Profile.objects.filter(user=user).first()
            if (
                user.username != username
                or user.email.casefold() != email.casefold()
                or profile is None
                or not profile.is_demo
                or profile.role != role
                or (admin and not user.is_superuser)
            ):
                raise CommandError(
                    f'Refusing to modify the existing account that conflicts with "{username}".'
                )
            return user, False

        if admin:
            user = User.objects.create_superuser(
                username=username,
                email=email,
                password=password,
                first_name=first_name,
                last_name=last_name,
            )
        else:
            user = User.objects.create_user(
                username=username,
                email=email,
                password=password,
                first_name=first_name,
                last_name=last_name,
            )
        Profile.objects.create(
            user=user,
            role=role,
            phone=f'+91 {phone[:5]} {phone[5:]}',
            locality='Davangere, Karnataka',
            is_demo=True,
        )
        return user, True

    def _ensure_customers(self, password, created):
        customers = []
        for username, first_name, last_name, phone, address in CUSTOMERS:
            customer, was_created = self._get_or_create_demo_user(
                username, first_name, last_name, phone,
                Profile.Role.CUSTOMER, password,
            )
            created['customers'] += int(was_created)
            customers.append((customer, address))
        return customers

    def _ensure_providers(self, categories, password, created):
        providers = []
        for username, first_name, last_name, category_name, phone, skills, experience in PROVIDERS:
            provider, was_created = self._get_or_create_demo_user(
                username, first_name, last_name, phone,
                Profile.Role.PROVIDER, password,
            )
            created['providers'] += int(was_created)
            profile, profile_created = ProviderProfile.objects.get_or_create(
                user=provider,
                defaults={
                    'category': categories[category_name],
                    'business_name': f'{first_name} {last_name} Services',
                    'skills': skills,
                    'experience_years': experience,
                    'service_areas': 'Davangere',
                    'availability': 'Monday to Saturday, 9 AM to 6 PM',
                    'verified': True,
                    'is_demo': True,
                },
            )
            if not profile_created and (
                not profile.is_demo or profile.category_id != categories[category_name].pk
            ):
                raise CommandError(
                    f'Refusing to modify the existing provider profile for "{username}".'
                )
            providers.append(provider)
        return providers

    def _ensure_listings(self, providers, created):
        listings = []
        for provider in providers:
            category = provider.provider_profile.category
            title = f'Phase 3 {category.name} Service'
            listing = ServiceListing.objects.filter(provider=provider, title=title).first()
            if listing and not listing.is_demo:
                raise CommandError(f'Refusing to modify the existing listing "{title}".')
            if listing is None:
                listing = ServiceListing.objects.create(
                    provider=provider,
                    category=category,
                    title=title,
                    description=f'Local {category.name.lower()} services for common household requests.',
                    service_area='Davangere',
                    price_from=250,
                    is_active=True,
                    is_demo=True,
                )
                created['listings'] += 1
            listings.append(listing)
        return listings

    @staticmethod
    def _ensure_admin(password):
        Command._get_or_create_demo_user(
            'phase3_demo_admin',
            'Findora',
            'Administrator',
            '9876541099',
            Profile.Role.STAFF,
            password,
            admin=True,
        )

    def _ensure_bookings(self, customers, listings, created):
        today = timezone.localdate()
        samples = (
            (0, 0, 'Leaking kitchen tap repair', Booking.Status.PENDING, 2),
            (1, 1, 'Bathroom pipe inspection', Booking.Status.ACCEPTED, 3),
            (2, 2, 'Repair a loose dining chair', Booking.Status.IN_PROGRESS, 4),
            (0, 2, 'Build and install a small bookshelf', Booking.Status.COMPLETED, 5),
        )
        for customer_index, listing_index, description, status, day_offset in samples:
            customer, address = customers[customer_index]
            listing = listings[listing_index]
            booking, was_created = Booking.objects.get_or_create(
                customer=customer,
                listing=listing,
                issue_description=f'Phase 3 demo: {description}',
                defaults={
                    'address': address,
                    'contact_phone': customer.profile.phone,
                    'locality': 'Davangere',
                    'preferred_date': today + timedelta(days=day_offset),
                    'preferred_time': time(10),
                    'status': status,
                    'is_demo': True,
                },
            )
            if not booking.is_demo:
                raise CommandError('A sample booking conflicts with a non-demo record.')
            created['bookings'] += int(was_created)
            if status == Booking.Status.COMPLETED and not Review.objects.filter(booking=booking).exists():
                Review.objects.create(
                    booking=booking,
                    rating=5,
                    comment='Friendly, reliable service with a careful finish.',
                    is_demo=True,
                )
                created['reviews'] += 1