import csv
import os
import tempfile
from datetime import time, timedelta
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import Group, Permission, User
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from core.models import (
    Booking,
    BookingStatusHistory,
    Category,
    Profile,
    ProviderProfile,
    Review,
    ServiceListing,
    TeamAdminAccount,
)


DEFAULT_PASSWORD = '246810'
DEMO_STAFF_GROUP = 'Findora Demo Staff (seed_findora_demo)'
CSV_FIELDS = ('Serial Number', 'Name', 'Username', 'Email', 'Role', 'Default Password')

CUSTOMERS = (
    ('Aditi', 'Rao', '12 Demo Cross, MCC B Block', '9000010001'),
    ('Rohan', 'Shetty', '8 Sample Road, Vidyanagar', '9000010002'),
    ('Priya', 'Hegde', '31 Fictional Layout, PJ Extension', '9000010003'),
    ('Arjun', 'Kulkarni', '4 Demo Main Road, SS Layout', '9000010004'),
    ('Kavya', 'Patil', '17 Sample Street, Nijalingappa Layout', '9000010005'),
    ('Nikhil', 'Gowda', '22 Demo Avenue, Shamanur Road', '9000010006'),
    ('Sneha', 'Desai', '6 Fictional Cross, Davangere', '9000010007'),
    ('Vivek', 'Bhat', '45 Sample Main, KTJ Nagar', '9000010008'),
    ('Meera', 'Joshi', '9 Demo Lane, Vinobha Nagar', '9000010009'),
    ('Ananya', 'Naik', '28 Sample Road, Davangere', '9000010010'),
)

PROVIDERS = (
    ('Suresh', 'Kumar', 'Electrician', '9000020001', 'Wiring, lighting, and safe electrical repairs', 8, 450),
    ('Lakshmi', 'Bhat', 'Plumber', '9000020002', 'Leak repair, taps, drains, and bathroom fittings', 7, 350),
    ('Mahesh', 'Rao', 'Carpenter', '9000020003', 'Furniture repair, shelving, doors, and cabinetry', 11, 500),
    ('Divya', 'Shetty', 'Home Cleaning', '9000020004', 'Deep cleaning for kitchens, bathrooms, and homes', 5, 300),
    ('Prakash', 'Hegde', 'Appliance Repair', '9000020005', 'Diagnosis and repair for common home appliances', 9, 400),
    ('Shilpa', 'Patil', 'Painting', '9000020006', 'Interior painting and careful surface preparation', 6, 425),
    ('Kiran', 'Gowda', 'AC Repair', '9000020007', 'Air conditioner servicing and cooling diagnostics', 10, 550),
    ('Farhan', 'Ahmed', 'Mechanic', '9000020008', 'Two-wheeler inspection and routine maintenance', 12, 500),
    ('Mala', 'Desai', 'Pest Control', '9000020009', 'Household pest inspection and treatment advice', 4, 375),
    ('Vijay', 'Joshi', 'Home Maintenance', '9000020010', 'General home repairs and seasonal maintenance', 13, 475),
)

CATEGORY_DETAILS = {
    'Electrician': ('Electrical wiring, lighting, and repair services.', Category.Icon.BOLT),
    'Plumber': ('Plumbing repair and fixture installation.', Category.Icon.WRENCH),
    'Carpenter': ('Carpentry, furniture, and fixture repairs.', Category.Icon.WRENCH),
    'Home Cleaning': ('Home cleaning and household upkeep.', Category.Icon.CLEANING),
    'Appliance Repair': ('Household appliance diagnostics and repair.', Category.Icon.WRENCH),
    'Painting': ('Interior painting and surface preparation.', Category.Icon.PAINTBRUSH),
    'AC Repair': ('Air conditioning maintenance and repair.', Category.Icon.WRENCH),
    'Mechanic': ('Vehicle inspection and routine maintenance.', Category.Icon.WRENCH),
    'Pest Control': ('Household pest inspection and treatment.', Category.Icon.HOME),
    'Home Maintenance': ('General home repair and maintenance.', Category.Icon.HOME),
}

STAFF = (
    ('Anil', 'Kumar', 'Dashboard Viewer', ('view_findora_dashboard',)),
    ('Deepa', 'Shetty', 'Category Viewer', ('view_findora_dashboard', 'view_category')),
    ('Manoj', 'Hegde', 'Listing Viewer', ('view_findora_dashboard', 'view_servicelisting')),
    ('Shruthi', 'Rao', 'Provider Viewer', ('view_findora_dashboard', 'view_providerprofile')),
    ('Rahul', 'Patil', 'Customer Viewer', ('view_findora_dashboard', 'view_profile')),
    ('Keerthi', 'Gowda', 'Booking Viewer', ('view_findora_dashboard', 'view_booking')),
    ('Vinay', 'Desai', 'Review Viewer', ('view_findora_dashboard', 'view_review')),
    ('Shilpa', 'Bhat', 'Complaint Viewer', ('view_findora_dashboard', 'view_complaint')),
    ('Naveen', 'Joshi', 'Booking Coordinator', (
        'view_findora_dashboard', 'view_booking', 'change_booking',
    )),
    ('Asha', 'Kulkarni', 'Support Coordinator', (
        'view_findora_dashboard', 'view_complaint', 'change_complaint',
    )),
)

REVIEW_COMMENTS = (
    'The work was completed carefully and the service was easy to arrange.',
    'Friendly communication and a tidy finish.',
    'The repair was explained clearly and completed as agreed.',
    'Reliable service and helpful advice.',
    'The appointment went smoothly from start to finish.',
    'Good workmanship and clear updates.',
    'The issue was resolved in one visit.',
    'Professional service and a clean work area.',
    'The estimate was clear and the work was thorough.',
    'A helpful and dependable local service.',
)


class Command(BaseCommand):
    help = 'Create 10 customers, 10 providers, and 10 limited-permission staff demo accounts.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--password',
            default=os.environ.get('FINDORA_DEMO_PASSWORD', DEFAULT_PASSWORD),
            help='Password for demo accounts (default: FINDORA_DEMO_PASSWORD or 246810).',
        )
        parser.add_argument(
            '--csv-path',
            default=str(settings.BASE_DIR / 'findora_demo_credentials.csv'),
            help='Output path for the temporary demo credentials CSV.',
        )

    def handle(self, *args, **options):
        if args:
            raise CommandError('This command does not accept positional arguments.')
        password = options['password']
        if not password:
            raise CommandError('The demo password must not be empty.')

        csv_path = Path(options['csv_path']).expanduser().resolve()
        if not csv_path.parent.is_dir():
            raise CommandError(f'CSV output directory does not exist: {csv_path.parent}')
        staff_permissions = self._load_staff_permissions()
        created = {'customers': 0, 'providers': 0, 'staff': 0, 'bookings': 0, 'reviews': 0}
        credentials = []

        try:
            with transaction.atomic():
                staff_group = self._get_staff_group()
                categories = self._ensure_categories()
                customers = self._ensure_customers(password, created, credentials)
                providers = self._ensure_providers(
                    categories, password, created, credentials,
                )
                self._ensure_bookings(customers, providers, created)
                self._ensure_staff(staff_group, staff_permissions, password, created, credentials)
                self._check_seed_totals(staff_group)
        except IntegrityError as error:
            raise CommandError(
                'A database uniqueness conflict prevented demo seeding; the transaction was rolled back.'
            ) from error

        try:
            self._write_credentials(csv_path, credentials)
        except OSError as error:
            raise CommandError(
                'Demo records were committed, but the credentials CSV could not be written. '
                f'Choose a writable path with --csv-path. Details: {error}'
            ) from error

        self.stdout.write(self.style.SUCCESS('Findora second-review demo data is ready.'))
        self.stdout.write(
            'Demo account totals: 10 customers, 10 providers, 10 staff (30 total).'
        )
        self.stdout.write(
            'Created this run: ' + ', '.join(
                f'{count} {name}' for name, count in created.items()
            )
        )
        self.stdout.write(
            f'Database: {self._database_name()} at {self._database_host()} '
            f'({self._database_engine()})'
        )
        self.stdout.write(f'Credentials CSV: {csv_path}')
        self.stdout.write(
            'Password source: --password, FINDORA_DEMO_PASSWORD, or the demo default.'
        )

    @staticmethod
    def _load_staff_permissions():
        codenames = {codename for staff_record in STAFF for codename in staff_record[3]}
        permissions = {
            permission.codename: permission
            for permission in Permission.objects.filter(
                content_type__app_label='core',
                codename__in=codenames,
            ).select_related('content_type')
        }
        missing = codenames - permissions.keys()
        if missing:
            raise CommandError(
                'Required Findora permissions are missing: '
                + ', '.join(sorted(missing))
                + '. Apply the existing migrations before seeding.'
            )
        return permissions

    @staticmethod
    def _get_staff_group():
        group = Group.objects.get_or_create(name=DEMO_STAFF_GROUP)[0]
        if group.permissions.exists():
            raise CommandError(
                f'The reserved demo staff group "{DEMO_STAFF_GROUP}" has unexpected permissions.'
            )
        return group

    @staticmethod
    def _ensure_categories():
        categories = {}
        for name, (description, icon) in CATEGORY_DETAILS.items():
            category = Category.objects.get_or_create(
                name=name,
                defaults={
                    'description': description,
                    'icon': icon,
                    'is_active': True,
                    'is_demo': True,
                },
            )[0]
            if not category.is_active:
                raise CommandError(
                    f'The existing category "{name}" is inactive; it was not changed.'
                )
            categories[name] = category
        return categories

    def _ensure_customers(self, password, created, credentials):
        customers = []
        for index, (first_name, last_name, address, phone) in enumerate(CUSTOMERS, start=1):
            username = f'findora_demo_customer_{index:02d}'
            email = f'findora.demo.customer{index:02d}@example.com'
            user, was_created = self._get_demo_user(
                username=username,
                email=email,
                first_name=first_name,
                last_name=last_name,
                password=password,
                is_staff=False,
                marker=lambda existing: Profile.objects.filter(
                    user=existing,
                    role=Profile.Role.CUSTOMER,
                    is_demo=True,
                ).exists(),
            )
            if was_created:
                created['customers'] += 1
            profile = Profile.objects.get_or_create(
                user=user,
                defaults={
                    'role': Profile.Role.CUSTOMER,
                    'phone': f'+91 {phone[:5]} {phone[5:]}',
                    'locality': 'Davangere, Karnataka',
                    'is_demo': True,
                },
            )[0]
            if not profile.is_demo or profile.role != Profile.Role.CUSTOMER:
                raise CommandError(f'Refusing to modify the non-demo profile for {username}.')
            profile.phone = f'+91 {phone[:5]} {phone[5:]}'
            profile.locality = 'Davangere, Karnataka'
            profile.save(update_fields=['phone', 'locality', 'updated_at'])
            customers.append((user, address))
            credentials.append((user.get_full_name(), username, email, 'Customer', password))
        return customers

    def _ensure_providers(self, categories, password, created, credentials):
        providers = []
        for index, (
            first_name, last_name, category_name, phone, skills, experience, price,
        ) in enumerate(PROVIDERS, start=1):
            username = f'findora_demo_provider_{index:02d}'
            email = f'findora.demo.provider{index:02d}@gmail.com'
            user, was_created = self._get_demo_user(
                username=username,
                email=email,
                first_name=first_name,
                last_name=last_name,
                password=password,
                is_staff=False,
                marker=lambda existing: (
                    Profile.objects.filter(
                        user=existing,
                        role=Profile.Role.PROVIDER,
                        is_demo=True,
                    ).exists()
                    and ProviderProfile.objects.filter(user=existing, is_demo=True).exists()
                ),
            )
            if was_created:
                created['providers'] += 1
            profile = Profile.objects.get_or_create(
                user=user,
                defaults={
                    'role': Profile.Role.PROVIDER,
                    'phone': f'+91 {phone[:5]} {phone[5:]}',
                    'locality': 'Davangere, Karnataka',
                    'is_demo': True,
                },
            )[0]
            if not profile.is_demo or profile.role != Profile.Role.PROVIDER:
                raise CommandError(f'Refusing to modify the non-demo profile for {username}.')
            profile.phone = f'+91 {phone[:5]} {phone[5:]}'
            profile.locality = 'Davangere, Karnataka'
            profile.save(update_fields=['phone', 'locality', 'updated_at'])

            provider_profile = ProviderProfile.objects.get_or_create(
                user=user,
                defaults={
                    'business_name': f'{first_name} {last_name} {category_name}',
                    'bio': (
                        f'Demo profile: {first_name} offers {category_name.lower()} services '
                        'for homes in Davangere, Karnataka.'
                    ),
                    'skills': skills,
                    'experience_years': experience,
                    'service_areas': 'Davangere, Karnataka',
                    'availability': 'Monday-Saturday, 9:00 AM-6:00 PM',
                    'verified': True,
                    'is_demo': True,
                },
            )[0]
            if not provider_profile.is_demo:
                raise CommandError(f'Refusing to modify the non-demo provider profile for {username}.')
            provider_profile.business_name = f'{first_name} {last_name} {category_name}'
            provider_profile.bio = (
                f'Demo profile: {first_name} offers {category_name.lower()} services '
                'for homes in Davangere, Karnataka.'
            )
            provider_profile.skills = skills
            provider_profile.experience_years = experience
            provider_profile.service_areas = 'Davangere, Karnataka'
            provider_profile.availability = 'Monday-Saturday, 9:00 AM-6:00 PM'
            provider_profile.verified = True
            provider_profile.save()

            title = f'Findora Demo - {category_name} service {index:02d}'
            listing = ServiceListing.objects.get_or_create(
                provider=user,
                title=title,
                defaults={
                    'category': categories[category_name],
                    'description': (
                        f'Demo listing for {category_name.lower()} in Davangere. '
                        f'Sample services: {skills}.'
                    ),
                    'service_area': 'Davangere, Karnataka',
                    'price_from': Decimal(price),
                    'is_active': True,
                    'is_demo': True,
                },
            )[0]
            if not listing.is_demo:
                raise CommandError(f'Refusing to modify the non-demo service listing "{title}".')
            listing.category = categories[category_name]
            listing.description = (
                f'Demo listing for {category_name.lower()} in Davangere. '
                f'Sample services: {skills}.'
            )
            listing.service_area = 'Davangere, Karnataka'
            listing.price_from = Decimal(price)
            listing.is_active = True
            listing.save()
            providers.append((user, listing))
            credentials.append((user.get_full_name(), username, email, 'Provider', password))
        return providers

    def _ensure_bookings(self, customers, providers, created):
        today = timezone.localdate()
        transitions = (
            (Booking.Status.PENDING, Booking.Status.ACCEPTED),
            (Booking.Status.ACCEPTED, Booking.Status.IN_PROGRESS),
            (Booking.Status.IN_PROGRESS, Booking.Status.COMPLETED),
        )
        for index, ((customer, address), (provider, listing)) in enumerate(
            zip(customers, providers), start=1,
        ):
            description = f'FINDORA DEMO: Completed home service {index:02d}.'
            booking, was_created = Booking.objects.get_or_create(
                customer=customer,
                listing=listing,
                issue_description=description,
                defaults={
                    'address': address,
                    'locality': 'Davangere, Karnataka',
                    'preferred_date': today - timedelta(days=14 - index),
                    'preferred_time': time(9 + index % 8, 0),
                    'status': Booking.Status.COMPLETED,
                    'is_demo': True,
                },
            )
            if not booking.is_demo:
                raise CommandError(
                    f'Refusing to modify the non-demo booking for {customer.username}.'
                )
            if was_created:
                created['bookings'] += 1
            booking.address = address
            booking.locality = 'Davangere, Karnataka'
            booking.preferred_date = today - timedelta(days=14 - index)
            booking.preferred_time = time(9 + index % 8, 0)
            booking.status = Booking.Status.COMPLETED
            booking.save()

            for previous_status, new_status in transitions:
                history = BookingStatusHistory.objects.get_or_create(
                    booking=booking,
                    previous_status=previous_status,
                    new_status=new_status,
                    defaults={'changed_by': provider, 'is_demo': True},
                )[0]
                if not history.is_demo:
                    raise CommandError(
                        f'Refusing to modify non-demo status history for booking {booking.pk}.'
                    )
                history.changed_by = provider
                history.save(update_fields=['changed_by'])

            review, review_created = Review.objects.get_or_create(
                booking=booking,
                defaults={
                    'rating': 4 + index % 2,
                    'comment': f'DEMO: {REVIEW_COMMENTS[index - 1]}',
                    'is_public': True,
                    'is_demo': True,
                },
            )
            if not review.is_demo:
                raise CommandError(
                    f'Refusing to modify the non-demo review for booking {booking.pk}.'
                )
            if review_created:
                created['reviews'] += 1
            review.rating = 4 + index % 2
            review.comment = f'DEMO: {REVIEW_COMMENTS[index - 1]}'
            review.is_public = True
            review.save()

    def _ensure_staff(self, staff_group, permissions, password, created, credentials):
        for index, (first_name, last_name, role, codenames) in enumerate(STAFF, start=1):
            username = f'findora_demo_staff_{index:02d}'
            email = f'findora.demo.staff{index:02d}@example.com'
            assigned_permissions = [permissions[codename] for codename in codenames]
            user, was_created = self._get_demo_user(
                username=username,
                email=email,
                first_name=first_name,
                last_name=last_name,
                password=password,
                is_staff=True,
                marker=lambda existing: (
                    existing.groups.filter(pk=staff_group.pk).exists()
                    and TeamAdminAccount.objects.filter(user=existing).exists()
                ),
            )
            if was_created:
                created['staff'] += 1
                user.groups.add(staff_group)
                TeamAdminAccount.objects.create(user=user, must_change_password=False)
            elif user.groups.exclude(pk=staff_group.pk).exists():
                raise CommandError(
                    f'Refusing to change unrelated group memberships for {username}.'
                )

            user.groups.set([staff_group])
            user.user_permissions.set(assigned_permissions)
            user.team_admin_account.must_change_password = False
            user.team_admin_account.save(update_fields=['must_change_password', 'updated_at'])
            credentials.append((user.get_full_name(), username, email, f'Staff - {role}', password))

    def _get_demo_user(
        self, *, username, email, first_name, last_name, password, is_staff, marker,
    ):
        matching_users = User.objects.filter(username__iexact=username)
        if matching_users.count() > 1:
            raise CommandError(
                f'Multiple accounts match reserved demo username "{username}"; '
                'no existing account was changed.'
            )
        user = matching_users.first()
        matching_emails = User.objects.filter(email__iexact=email)
        was_created = user is None
        if user is not None:
            if (
                user.username != username
                or not marker(user)
                or matching_emails.exclude(pk=user.pk).exists()
                or user.email.casefold() != email.casefold()
                or user.first_name != first_name
                or user.last_name != last_name
                or user.is_staff != is_staff
                or user.is_superuser
            ):
                raise CommandError(
                    f'Reserved demo username "{username}" is already used by another account; '
                    'no existing account was changed.'
                )
        elif matching_emails.exists():
            raise CommandError(
                f'Reserved demo email "{email}" is already used by another account; '
                'no existing account was changed.'
            )
        else:
            user = User(username=username)

        user.email = email
        user.first_name = first_name
        user.last_name = last_name
        user.is_active = True
        user.is_staff = is_staff
        user.is_superuser = False
        user.set_password(password)
        user.save()
        return user, was_created

    @staticmethod
    def _check_seed_totals(staff_group):
        customer_count = Profile.objects.filter(
            user__username__startswith='findora_demo_customer_',
            role=Profile.Role.CUSTOMER,
            is_demo=True,
        ).count()
        provider_count = Profile.objects.filter(
            user__username__startswith='findora_demo_provider_',
            role=Profile.Role.PROVIDER,
            is_demo=True,
        ).count()
        staff_count = User.objects.filter(
            username__startswith='findora_demo_staff_',
            groups=staff_group,
            team_admin_account__isnull=False,
            is_staff=True,
            is_superuser=False,
        ).distinct().count()
        if (customer_count, provider_count, staff_count) != (10, 10, 10):
            raise CommandError(
                'The demo account totals did not validate; the transaction was rolled back.'
            )

    @staticmethod
    def _write_credentials(path, credentials):
        temporary_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode='w',
                encoding='utf-8-sig',
                newline='',
                dir=path.parent,
                prefix=f'.{path.name}.',
                suffix='.tmp',
                delete=False,
            ) as output:
                temporary_path = Path(output.name)
                writer = csv.writer(output)
                writer.writerow(CSV_FIELDS)
                for serial, (name, username, email, role, password) in enumerate(
                    credentials, start=1,
                ):
                    writer.writerow((serial, name, username, email, role, password))
            os.replace(temporary_path, path)
        finally:
            if temporary_path is not None and temporary_path.exists():
                temporary_path.unlink()

    @staticmethod
    def _database_name():
        return str(connection.settings_dict['NAME'])

    @staticmethod
    def _database_host():
        return str(connection.settings_dict.get('HOST') or '(local default)')

    @staticmethod
    def _database_engine():
        return str(connection.settings_dict['ENGINE']).rsplit('.', 1)[-1]
