import re
from io import BytesIO
from tempfile import TemporaryDirectory
from datetime import date, time, timedelta

from django.contrib.auth import authenticate
from django.contrib.auth.models import Group, Permission, User
from django.contrib.contenttypes.models import ContentType
from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core import mail
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from PIL import Image

from .models import (
    Booking, BookingStatusHistory, Category, Complaint, Notification, Profile,
    ProviderProfile, Review, ServiceListing, TeamAdminAccount,
)


class FindoraWorkflowTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(username='customer', password='Strong-test-pass-91')
        Profile.objects.create(
            user=self.customer,
            role=Profile.Role.CUSTOMER,
            phone='+91 98765 43210',
        )
        self.provider = User.objects.create_user(username='provider', password='Strong-test-pass-92')
        Profile.objects.create(user=self.provider, role=Profile.Role.PROVIDER)
        ProviderProfile.objects.create(user=self.provider, business_name='Local Fixers',
                                       service_areas='Central', verified=True)
        self.other_customer = User.objects.create_user(username='other', password='Strong-test-pass-93')
        Profile.objects.create(user=self.other_customer, role=Profile.Role.CUSTOMER)
        self.category = Category.objects.create(name='Plumbing')
        self.listing = ServiceListing.objects.create(
            provider=self.provider, category=self.category, title='Pipe repair',
            description='Residential plumbing repairs', service_area='Central',
        )

    def test_registration_creates_customer_profile_without_staff_access(self):
        response = self.client.post(reverse('register'), {
            'username': 'newcustomer', 'first_name': 'New', 'email': 'new@example.com',
            'phone': '98765 43210',
            'role': Profile.Role.CUSTOMER, 'password1': 'password',
            'password2': 'password',
        })
        self.assertRedirects(response, reverse('home'))
        user = User.objects.get(username='newcustomer')
        self.assertEqual(user.profile.role, Profile.Role.CUSTOMER)
        self.assertEqual(user.profile.phone, '+91 98765 43210')
        self.assertFalse(user.is_staff)
        self.assertNotEqual(user.password, 'password')
        self.assertTrue(user.check_password('password'))
        self.client.logout()
        login_response = self.client.post(reverse('login'), {
            'username': 'newcustomer',
            'password': 'password',
        })
        self.assertRedirects(login_response, reverse('dashboard'))

    def test_registration_requires_eight_characters_and_matching_passwords(self):
        cases = (
            ('shortpassword', 'short7!', 'short7!', 'at least 8 characters'),
            ('mismatchedpassword', 'demo-password', 'other-password', 'didn’t match'),
        )
        for username, password1, password2, message in cases:
            with self.subTest(username=username):
                response = self.client.post(reverse('register'), {
                    'username': username,
                    'first_name': 'New',
                    'email': f'{username}@example.com',
                    'phone': '98765 43210',
                    'role': Profile.Role.CUSTOMER,
                    'password1': password1,
                    'password2': password2,
                })
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, message)
                self.assertFalse(User.objects.filter(username=username).exists())

    def test_signup_hides_global_password_help_and_renders_two_toggles(self):
        response = self.client.get(reverse('register'))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'Your password can’t be too similar')
        self.assertContains(response, 'aria-label="Show password"')
        self.assertContains(response, 'aria-label="Show password confirmation"')

    def test_registration_reports_duplicate_username_and_email(self):
        User.objects.create_user(
            username='existinguser', email='existing@example.com', password='Strong-test-pass-123',
        )
        cases = (
            ('existinguser', 'available@example.com', 'username', 'username is already taken'),
            ('availableuser', 'EXISTING@example.com', 'email', 'email already exists'),
        )
        for username, email, field, message in cases:
            with self.subTest(field=field):
                response = self.client.post(reverse('register'), {
                    'username': username,
                    'first_name': 'New',
                    'email': email,
                    'phone': '98765 43210',
                    'role': Profile.Role.CUSTOMER,
                    'password1': 'Strong-test-pass-124',
                    'password2': 'Strong-test-pass-124',
                })
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, message)
                self.assertEqual(User.objects.filter(username='availableuser').count(), 0)

    def test_registration_accepts_custom_usernames_and_they_can_log_in(self):
        registrations = (
            ('Alex Smith+helper!', 'alex.helper@example.com', 'Strong-test-pass-131'),
            ('Mina (North) #2', 'mina.north@example.com', 'Strong-test-pass-132'),
        )
        for username, email, password in registrations:
            with self.subTest(username=username):
                response = self.client.post(reverse('register'), {
                    'username': username,
                    'first_name': 'New',
                    'email': email,
                    'phone': '98765 43210',
                    'role': Profile.Role.CUSTOMER,
                    'password1': password,
                    'password2': password,
                })
                self.assertRedirects(response, reverse('home'))
                self.assertTrue(User.objects.filter(username=username).exists())
                self.client.logout()

                login_response = self.client.post(reverse('login'), {
                    'username': username,
                    'password': password,
                })
                self.assertRedirects(login_response, reverse('dashboard'))
                self.client.logout()

    def test_registration_username_is_required_trimmed_and_has_no_rule_help_text(self):
        response = self.client.get(reverse('register'))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, '150 characters or fewer')
        self.assertNotContains(response, 'Letters, digits and @/./+/-/_ only')

        response = self.client.post(reverse('register'), {
            'username': '   ',
            'first_name': 'New',
            'email': 'blank.username@example.com',
            'phone': '98765 43210',
            'role': Profile.Role.CUSTOMER,
            'password1': 'Strong-test-pass-133',
            'password2': 'Strong-test-pass-133',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'This field is required.')
        self.assertFalse(User.objects.filter(email='blank.username@example.com').exists())

    def test_public_registration_cannot_create_an_administrator(self):
        response = self.client.post(reverse('register'), {
            'username': 'publicadmin',
            'first_name': 'Public',
            'email': 'publicadmin@example.com',
            'phone': '98765 43210',
            'role': 'admin',
            'password1': 'Strong-test-pass-108',
            'password2': 'Strong-test-pass-108',
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(username='publicadmin').exists())
        self.assertContains(response, 'Select a valid choice')

    def test_listing_search_uses_verified_provider_records(self):
        response = self.client.get(reverse('service_list'), {'q': 'pipe', 'locality': 'Central'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Pipe repair')
        self.assertContains(response, reverse('booking_create', args=[self.listing.pk]))

    def test_category_and_locality_search_normalizes_case_and_whitespace(self):
        self.listing.service_area = 'North   Central'
        self.listing.save(update_fields=['service_area'])
        self.provider.provider_profile.service_areas = ' North   Central '
        self.provider.provider_profile.experience_years = 4
        self.provider.provider_profile.availability = 'Weekdays'
        self.provider.provider_profile.save()

        other_provider = User.objects.create_user(username='south_provider', password='Strong-test-pass-301')
        Profile.objects.create(user=other_provider, role=Profile.Role.PROVIDER, locality='South')
        ProviderProfile.objects.create(
            user=other_provider, service_areas='South', verified=True,
        )
        other_listing = ServiceListing.objects.create(
            provider=other_provider, category=self.category, title='South pipe repair',
            description='Repairs in a different area', service_area='South',
        )
        query = '  NORTH    CENTRAL '

        search_response = self.client.get(
            reverse('service_list'), {'category': self.category.pk, 'locality': query},
        )
        self.assertContains(search_response, 'Pipe repair')
        self.assertNotContains(search_response, 'South pipe repair')
        self.assertContains(search_response, "4 years' experience")
        self.assertContains(search_response, 'Weekdays')
        self.assertContains(search_response, 'Book Service')
        self.assertEqual(search_response.context['locality'], 'NORTH CENTRAL')

        category_response = self.client.get(
            reverse('category_detail', args=[self.category.slug]), {'locality': query},
        )
        self.assertContains(category_response, 'Pipe repair')
        self.assertNotContains(category_response, 'South pipe repair')
        self.assertContains(category_response, 'View Profile')

        next_category = Category.objects.create(name='Carpentry')
        next_listing = ServiceListing.objects.create(
            provider=self.provider, category=next_category, title='North cabinet repair',
            description='Cabinet repair service', service_area='North Central',
        )
        retained_response = self.client.get(reverse('category_detail', args=[next_category.slug]))
        self.assertContains(retained_response, next_listing.title)
        self.assertNotContains(retained_response, other_listing.title)
        self.assertEqual(retained_response.context['locality'], 'NORTH CENTRAL')

    def test_registration_post_works_with_csrf_on_findora_vercel_origin(self):
        hostname = 'findora-457w.vercel.app'
        self.assertIn(f'https://{hostname}', settings.CSRF_TRUSTED_ORIGINS)
        csrf_client = Client(enforce_csrf_checks=True)
        registration_page = csrf_client.get(
            reverse('register'), secure=True, HTTP_HOST=hostname,
        )
        self.assertEqual(registration_page.status_code, 200)
        token = re.search(
            r'name="csrfmiddlewaretoken" value="([^"]+)"',
            registration_page.content.decode(),
        ).group(1)

        response = csrf_client.post(
            reverse('register'),
            {
                'csrfmiddlewaretoken': token,
                'username': 'csrfregistration',
                'first_name': 'CSRF',
                'email': 'csrfregistration@example.com',
                'phone': '98765 43210',
                'role': Profile.Role.CUSTOMER,
                'password1': 'Strong-csrf-password-302!',
                'password2': 'Strong-csrf-password-302!',
            },
            secure=True,
            HTTP_HOST=hostname,
            HTTP_ORIGIN=f'https://{hostname}',
        )
        self.assertRedirects(response, reverse('home'))
        self.assertTrue(User.objects.filter(username='csrfregistration').exists())

    def test_public_pages_render(self):
        home_response = self.client.get(reverse('home'))
        self.assertEqual(home_response.status_code, 200)
        self.assertContains(home_response, 'href="/static/core/site.css?v=local-provider-search-2"')
        self.assertContains(home_response, 'src="/static/core/site.js"')
        self.assertContains(home_response, f'href="{reverse("staff_login")}"')
        self.assertContains(home_response, 'Staff Admin')
        self.assertContains(home_response, 'id="how-it-works"')
        self.assertContains(home_response, 'name="category"')
        self.assertEqual(self.client.get(reverse('about')).status_code, 200)
        self.assertEqual(self.client.get(reverse('login')).status_code, 200)
        self.assertEqual(self.client.get(reverse('register')).status_code, 200)
        self.assertEqual(self.client.get(reverse('category_detail', args=[self.category.slug])).status_code, 200)
        self.assertEqual(self.client.get(reverse('provider_detail', args=[self.provider.pk])).status_code, 200)

    def test_welcome_intro_is_css_driven_and_homepage_only(self):
        home_response = self.client.get(reverse('home'))
        self.assertContains(home_response, 'class="welcome-overlay" data-welcome-overlay')
        self.assertContains(home_response, 'Your neighborhood. Your services.')
        self.assertNotContains(home_response, 'sessionStorage')
        self.assertNotContains(home_response, 'localStorage')
        self.assertNotContains(home_response, 'welcome-intro-pending')
        for path in (reverse('login'), reverse('register'), reverse('service_list')):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertNotContains(response, 'data-welcome-overlay')

    def test_provider_skills_are_shown_before_booking(self):
        self.provider.provider_profile.skills = 'House wiring, Fan installation'
        self.provider.provider_profile.save(update_fields=['skills'])

        services_response = self.client.get(reverse('service_list'))
        self.assertContains(services_response, 'House wiring, Fan installation')
        self.assertContains(services_response, reverse('booking_create', args=[self.listing.pk]))

        profile_response = self.client.get(reverse('provider_detail', args=[self.provider.pk]))
        self.assertContains(profile_response, 'House wiring, Fan installation')

    def test_staff_login_includes_accessible_password_toggle(self):
        response = self.client.get(reverse('staff_login'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="username"')
        self.assertContains(response, 'name="password"')
        self.assertContains(response, 'aria-label="Show password"')
        self.assertContains(response, 'Sign in to administration')

    def test_staff_profile_updates_only_the_signed_in_admin_profile(self):
        owner = User.objects.create_superuser(
            username='owner', email='owner@example.com', password='Strong-test-pass-125',
        )
        self.client.force_login(owner)
        response = self.client.get(reverse('staff_profile'))
        self.assertEqual(response.status_code, 200)
        response = self.client.post(reverse('staff_profile'), {
            'first_name': 'Findora',
            'last_name': 'Owner',
            'email': 'admin@example.com',
            'is_superuser': '',
        })
        self.assertRedirects(response, reverse('staff_profile'))
        owner.refresh_from_db()
        self.assertEqual(owner.first_name, 'Findora')
        self.assertEqual(owner.last_name, 'Owner')
        self.assertEqual(owner.email, 'admin@example.com')
        self.assertTrue(owner.is_superuser)

    def test_private_admin_pages_render_for_superuser(self):
        owner = User.objects.create_superuser(
            username='owner', email='owner@example.com', password='Strong-test-pass-121',
        )
        booking = Booking.objects.create(
            customer=self.customer, listing=self.listing, issue_description='Review sample booking',
            address='Private address', locality='Central',
            preferred_date=date.today() + timedelta(days=1), preferred_time=time(9),
            status=Booking.Status.COMPLETED,
        )
        Review.objects.create(booking=booking, rating=5, comment='Helpful service')
        Complaint.objects.create(
            submitted_by=self.customer, booking=booking,
            subject='A sample complaint', message='A private support request.',
        )
        employee = User.objects.create_user(
            username='employee', password='Strong-test-pass-122', is_staff=True,
        )
        TeamAdminAccount.objects.create(user=employee, created_by=owner)
        self.client.force_login(owner)

        dashboard_response = self.client.get(reverse('staff_dashboard'))
        self.assertEqual(dashboard_response.status_code, 200)
        self.assertContains(dashboard_response, 'aria-controls="staff-sidebar"')
        self.assertContains(dashboard_response, 'aria-label="Open administration menu"')
        self.assertContains(dashboard_response, 'aria-hidden="true"')

        paths = [
            'staff_dashboard', 'staff_categories', 'staff_listings', 'staff_providers',
            'staff_customers', 'staff_bookings', 'staff_reviews', 'staff_complaints',
            'team_admins',
        ]
        for name in paths:
            with self.subTest(route=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 200)
        self.assertEqual(
            self.client.get(reverse('staff_listing_edit', args=[self.listing.pk])).status_code, 200,
        )

    def test_site_root_shows_home_page_for_authenticated_users(self):
        for user in (self.customer, self.provider):
            self.client.force_login(user)
            response = self.client.get('/')
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, 'Find Local Help. Book with Confidence.')
            self.assertContains(response, 'Find services')

    def test_successful_customer_login_lands_on_role_aware_dashboard(self):
        response = self.client.post(reverse('login'), {
            'username': self.customer.username,
            'password': 'Strong-test-pass-91',
        })
        self.assertRedirects(response, reverse('dashboard'))

    def test_provider_signup_prefills_role_and_creates_provider_profile(self):
        response = self.client.get(reverse('register'), {'role': Profile.Role.PROVIDER})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '<option value="provider" selected>')
        category, _ = Category.objects.get_or_create(name='Electrician')
        response = self.client.post(reverse('register'), {
            'username': 'newprovider', 'first_name': 'New', 'email': 'provider@example.com',
            'phone': '+91 98765 43210',
            'role': Profile.Role.PROVIDER, 'password1': 'Strong-test-pass-95',
            'password2': 'Strong-test-pass-95',
            'service_category': category.pk,
            'skills': 'House wiring\nFan installation, house wiring',
            'service_location': 'Springfield',
            'service_area': 'North District',
            'experience_years': '7',
        })
        self.assertRedirects(response, reverse('home'))
        user = User.objects.get(username='newprovider')
        self.assertEqual(user.profile.role, Profile.Role.PROVIDER)
        self.assertEqual(user.profile.locality, 'Springfield')
        self.assertTrue(ProviderProfile.objects.filter(user=user).exists())
        self.assertEqual(user.provider_profile.category, category)
        self.assertEqual(user.provider_profile.skills, 'House wiring, Fan installation')
        self.assertEqual(user.provider_profile.service_areas, 'North District')
        self.assertEqual(user.provider_profile.experience_years, 7)
        self.assertTrue(user.check_password('Strong-test-pass-95'))

    def test_provider_signup_requires_skills(self):
        category, _ = Category.objects.get_or_create(name='Plumber')
        response = self.client.post(reverse('register'), {
            'username': 'providerwithoutskills',
            'first_name': 'New',
            'email': 'providerwithoutskills@example.com',
            'phone': '98765 43210',
            'role': Profile.Role.PROVIDER,
            'password1': 'Strong-test-pass-96',
            'password2': 'Strong-test-pass-96',
            'service_category': category.pk,
            'service_location': 'Springfield',
            'service_area': 'North District',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Add at least one skill to register as a service provider.')
        self.assertFalse(User.objects.filter(username='providerwithoutskills').exists())

    def test_provider_signup_requires_category_location_and_service_area(self):
        response = self.client.post(reverse('register'), {
            'username': 'providerwithoutdetails',
            'first_name': 'New',
            'email': 'providerwithoutdetails@example.com',
            'phone': '98765 43210',
            'role': Profile.Role.PROVIDER,
            'password1': 'Strong-test-pass-97',
            'password2': 'Strong-test-pass-97',
            'skills': 'General repairs',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Choose a service category to register as a service provider.')
        self.assertContains(response, 'Enter a city or town for your service location.')
        self.assertContains(response, 'Enter a specific locality for your service area.')
        self.assertFalse(User.objects.filter(username='providerwithoutdetails').exists())


    def test_invalid_price_filter_is_reported(self):
        response = self.client.get(reverse('service_list'), {'min_price': 'not-a-price'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Price filters must be valid')

    def test_invalid_search_filters_are_reported_instead_of_silently_ignored(self):
        response = self.client.get(reverse('service_list'), {
            'category': 'invalid', 'min_experience': '-1', 'min_rating': '8',
        })
        self.assertContains(response, 'The selected category was invalid')
        self.assertContains(response, 'Minimum experience must be a non-negative whole number')
        self.assertContains(response, 'Minimum rating must be between 1 and 5')

    def test_inconsistent_price_range_is_reported(self):
        response = self.client.get(reverse('service_list'), {'min_price': '100', 'max_price': '50'})
        self.assertContains(response, 'Minimum price cannot be higher than maximum price')

    def test_hidden_reviews_do_not_affect_public_rating(self):
        booking = Booking.objects.create(
            customer=self.customer, listing=self.listing, issue_description='Repair tap',
            address='12 Example Street', locality='Central',
            preferred_date=date.today() + timedelta(days=1), preferred_time=time(9),
            status=Booking.Status.COMPLETED,
        )
        Review.objects.create(booking=booking, rating=1, is_public=False)
        response = self.client.get(reverse('service_list'))
        self.assertIsNone(response.context['page_obj'][0].avg_rating)

    def test_customer_can_request_and_track_booking(self):
        self.client.force_login(self.customer)
        response = self.client.post(reverse('booking_create', args=[self.listing.pk]), {
            'issue_description': 'Kitchen tap is leaking',
            'address': '12 Example Street',
            'contact_phone': '+91 98765 43210',
            'locality': 'Central',
            'preferred_date': (date.today() + timedelta(days=2)).isoformat(),
            'preferred_time': time(10, 30).isoformat(),
        })
        self.assertRedirects(response, reverse('booking_list'))
        booking = Booking.objects.get(customer=self.customer)
        self.assertEqual(booking.status, Booking.Status.PENDING)
        self.assertEqual(booking.listing.provider, self.provider)
        self.assertEqual(booking.contact_phone, '+91 98765 43210')
        self.assertEqual(self.provider.notifications.count(), 1)

    def test_provider_workflow_and_completed_booking_review(self):
        booking = Booking.objects.create(
            customer=self.customer, listing=self.listing, issue_description='Repair tap',
            address='12 Example Street', locality='Central',
            preferred_date=date.today() + timedelta(days=1), preferred_time=time(9),
        )
        self.client.force_login(self.provider)
        for action, expected in [
            ('accept', Booking.Status.ACCEPTED),
            ('start', Booking.Status.IN_PROGRESS),
            ('complete', Booking.Status.COMPLETED),
        ]:
            response = self.client.post(reverse('booking_transition', args=[booking.pk]), {'action': action})
            self.assertRedirects(response, reverse('booking_list'))
            booking.refresh_from_db()
            self.assertEqual(booking.status, expected)
            if expected == Booking.Status.ACCEPTED:
                self.assertContains(self.client.get(reverse('booking_list')), 'Call Customer')
        self.client.force_login(self.customer)
        response = self.client.post(reverse('review_create', args=[booking.pk]), {'rating': 5, 'comment': 'Great work'})
        self.assertRedirects(response, reverse('booking_list'))
        self.assertEqual(Review.objects.get(booking=booking).rating, 5)
        self.assertEqual(BookingStatusHistory.objects.filter(booking=booking).count(), 3)
        profile_response = self.client.get(reverse('provider_detail', args=[self.provider.pk]))
        self.assertContains(profile_response, '5.0 / 5')
        self.assertContains(profile_response, 'Great work')

    def test_customer_cannot_cancel_after_provider_accepts(self):
        booking = Booking.objects.create(
            customer=self.customer,
            listing=self.listing,
            issue_description='Repair tap',
            address='12 Example Street',
            locality='Central',
            preferred_date=date.today() + timedelta(days=1),
            preferred_time=time(9),
        )
        self.client.force_login(self.provider)
        self.client.post(reverse('booking_transition', args=[booking.pk]), {'action': 'accept'})

        self.client.force_login(self.customer)
        response = self.client.post(reverse('booking_transition', args=[booking.pk]), {'action': 'cancel'})
        self.assertEqual(response.status_code, 404)
        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.ACCEPTED)

    def test_unrelated_user_cannot_transition_or_view_another_customers_booking(self):
        booking = Booking.objects.create(
            customer=self.customer, listing=self.listing, issue_description='Repair tap',
            address='12 Example Street', locality='Central',
            preferred_date=date.today() + timedelta(days=1), preferred_time=time(9),
        )
        self.client.force_login(self.other_customer)
        response = self.client.post(reverse('booking_transition', args=[booking.pk]), {'action': 'cancel'})
        self.assertEqual(response.status_code, 404)
        response = self.client.get(reverse('booking_list'))
        self.assertNotContains(response, 'Repair tap')

    def test_unverified_providers_are_not_publicly_listed(self):
        self.provider.provider_profile.verified = False
        self.provider.provider_profile.save()
        response = self.client.get(reverse('service_list'))
        self.assertNotContains(response, 'Pipe repair')

    def test_profile_and_provider_dashboard_render(self):
        self.client.force_login(self.customer)
        self.assertEqual(self.client.get(reverse('profile_update')).status_code, 200)
        self.client.force_login(self.provider)
        response = self.client.get(reverse('dashboard'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Your services')
        self.assertContains(response, 'Recent reviews')
        self.assertContains(response, 'Active bookings')

    def test_registration_requires_and_normalizes_indian_phone_numbers(self):
        registration_page = self.client.get(reverse('register'))
        content = registration_page.content.decode()
        self.assertLess(content.index('name="email"'), content.index('name="phone"'))
        self.assertLess(content.index('name="phone"'), content.index('name="role"'))
        self.assertContains(registration_page, 'type="tel"')

        response = self.client.post(reverse('register'), {
            'username': 'badphone',
            'first_name': 'New',
            'email': 'badphone@example.com',
            'phone': '1234567890',
            'role': Profile.Role.CUSTOMER,
            'password1': 'Strong-test-pass-201',
            'password2': 'Strong-test-pass-201',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Enter a valid Indian mobile number.')
        self.assertFalse(User.objects.filter(username='badphone').exists())

        response = self.client.post(reverse('register'), {
            'username': 'goodphone',
            'first_name': 'New',
            'email': 'goodphone@example.com',
            'phone': '+91-98765-43210',
            'role': Profile.Role.CUSTOMER,
            'password1': 'Strong-test-pass-202',
            'password2': 'Strong-test-pass-202',
        })
        self.assertRedirects(response, reverse('home'))
        self.assertEqual(User.objects.get(username='goodphone').profile.phone, '+91 98765 43210')

    def test_profile_settings_and_editing_for_customer_provider_and_staff(self):
        self.provider.provider_profile.category = self.category
        self.provider.provider_profile.skills = 'Pipe fitting'
        self.provider.provider_profile.service_areas = 'Central'
        self.provider.provider_profile.experience_years = 4
        self.provider.provider_profile.save()
        owner = User.objects.create_superuser(
            username='profileowner', email='profileowner@example.com', password='Strong-test-pass-203',
        )

        for user, role, login_view, password in (
            (self.customer, 'Customer', 'login', 'Strong-test-pass-91'),
            (self.provider, 'Service provider', 'login', 'Strong-test-pass-92'),
            (owner, 'Staff/Admin', 'staff_login', 'Strong-test-pass-203'),
        ):
            with self.subTest(role=role):
                login_response = self.client.post(reverse(login_view), {
                    'username': user.username,
                    'password': password,
                })
                self.assertEqual(login_response.status_code, 302)
                response = self.client.get(reverse('profile'))
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, 'My Profile')
                self.assertContains(response, role)
                self.assertContains(response, 'Edit Profile')
                self.assertContains(response, 'Change password')
                if user.is_staff:
                    self.assertNotContains(response, 'My Bookings')
                else:
                    self.assertContains(response, 'My Bookings')

                edit_response = self.client.post(reverse('profile_update'), {
                    'first_name': 'Updated',
                    'last_name': 'Person',
                    'email': f'updated-{user.pk}@example.com',
                    'phone': '98765 43210',
                    'service_category': self.category.pk,
                    'skills': 'Electrical repair',
                    'service_location': 'Davangere',
                    'service_area': 'North locality',
                    'experience_years': '8',
                })
                self.assertRedirects(edit_response, reverse('profile'))
                user.refresh_from_db()
                self.assertEqual(user.first_name, 'Updated')
                self.assertEqual(user.email, f'updated-{user.pk}@example.com')
                self.assertEqual(user.profile.phone, '+91 98765 43210')
                if role == 'Service provider':
                    self.assertEqual(user.profile.locality, 'Davangere')
                    self.assertEqual(user.provider_profile.category, self.category)
                    self.assertEqual(user.provider_profile.skills, 'Electrical repair')
                    self.assertEqual(user.provider_profile.service_areas, 'North locality')
                    self.assertEqual(user.provider_profile.experience_years, 8)
                if user.is_staff:
                    self.assertEqual(user.profile.role, Profile.Role.STAFF)
                self.client.logout()

    def test_profile_edit_cannot_change_another_user(self):
        self.client.force_login(self.customer)
        response = self.client.post(reverse('profile_update'), {
            'user_id': self.other_customer.pk,
            'first_name': 'My updated name',
            'last_name': '',
            'email': 'customer-updated@example.com',
            'phone': '98765 43210',
        })
        self.assertRedirects(response, reverse('profile'))
        self.other_customer.refresh_from_db()
        self.assertNotEqual(self.other_customer.first_name, 'My updated name')
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.first_name, 'My updated name')

    def test_profile_picture_uploads_validate_content_and_are_private(self):
        users = (
            self.customer,
            self.provider,
            User.objects.create_superuser(
                username='pictureowner', email='pictureowner@example.com', password='Strong-test-pass-204',
            ),
        )
        formats = (('JPEG', 'jpg'), ('JPEG', 'jpeg'), ('PNG', 'png'), ('WEBP', 'webp'))
        with TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
            for index, (image_format, extension) in enumerate(formats):
                user = users[min(index, len(users) - 1)]
                buffer = BytesIO()
                Image.new('RGB', (16, 16), color='green').save(buffer, format=image_format)
                upload = SimpleUploadedFile(
                    f'avatar-{index}.{extension}',
                    buffer.getvalue(),
                    content_type=f'image/{extension}',
                )
                self.client.force_login(user)
                response = self.client.post(reverse('profile_update'), {
                    'first_name': user.first_name or 'Profile',
                    'last_name': user.last_name,
                    'email': user.email or f'picture-{user.pk}@example.com',
                    'phone': '98765 43210',
                    'profile_picture': upload,
                })
                self.assertRedirects(response, reverse('profile'))
                user.profile.refresh_from_db()
                self.assertTrue(user.profile.profile_picture.name)

                photo_response = self.client.get(reverse('profile_photo'))
                self.assertEqual(photo_response.status_code, 200)
                self.assertEqual(photo_response['Content-Type'], {
                    'jpg': 'image/jpeg',
                    'jpeg': 'image/jpeg',
                    'png': 'image/png',
                    'webp': 'image/webp',
                }[extension])
                self.assertEqual(photo_response['Cache-Control'], 'private, no-store')
                self.assertTrue(b''.join(photo_response.streaming_content))
                self.assertEqual(
                    self.client.get(f"/media/{user.profile.profile_picture.name}").status_code,
                    404,
                )

            self.client.force_login(self.provider)
            provider_photo = self.client.get(reverse('provider_photo', args=[self.provider.pk]))
            self.assertEqual(provider_photo.status_code, 200)
            self.assertEqual(provider_photo['Content-Type'], 'image/jpeg')
            self.assertTrue(b''.join(provider_photo.streaming_content))
            self.provider.provider_profile.verified = False
            self.provider.provider_profile.save(update_fields=['verified'])
            self.assertEqual(
                self.client.get(reverse('provider_photo', args=[self.provider.pk])).status_code,
                404,
            )

            self.client.force_login(self.other_customer)
            self.assertEqual(self.client.get(reverse('profile_photo')).status_code, 404)

            self.client.force_login(self.customer)
            invalid_upload = SimpleUploadedFile(
                'not-an-image.png', b'not an image', content_type='image/png',
            )
            response = self.client.post(reverse('profile_update'), {
                'first_name': 'Customer',
                'last_name': self.customer.last_name,
                'email': 'customer-picture@example.com',
                'phone': '98765 43210',
                'profile_picture': invalid_upload,
            })
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, 'Upload a valid JPG, JPEG, PNG, or WebP image.')

    def test_profile_picture_rejects_uploads_over_five_megabytes(self):
        upload = SimpleUploadedFile(
            'large.png',
            b'x' * (5 * 1024 * 1024 + 1),
            content_type='image/png',
        )
        self.client.force_login(self.customer)
        response = self.client.post(reverse('profile_update'), {
            'first_name': self.customer.first_name,
            'last_name': self.customer.last_name,
            'email': self.customer.email,
            'phone': '98765 43210',
            'profile_picture': upload,
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Choose an image no larger than 5 MB.')
        self.assertFalse(self.customer.profile.profile_picture)

    def test_password_change_checks_current_password_and_keeps_session(self):
        self.client.force_login(self.customer)
        change_page = self.client.get(reverse('password_change'))
        self.assertEqual(change_page.status_code, 200)
        self.assertContains(change_page, 'aria-label="Show old password"')
        self.assertContains(change_page, 'aria-label="Show new password"')
        self.assertContains(change_page, 'aria-label="Show new password confirmation"')
        response = self.client.post(reverse('password_change'), {
            'old_password': 'Strong-test-pass-91',
            'new_password1': 'Another-strong-password-201!',
            'new_password2': 'Another-strong-password-201!',
        })
        self.assertRedirects(response, reverse('profile'))
        self.assertTrue(self.client.session.get('_auth_user_id'))
        self.customer.refresh_from_db()
        self.assertTrue(self.customer.check_password('Another-strong-password-201!'))
        self.client.logout()
        login_response = self.client.post(reverse('login'), {
            'username': self.customer.username,
            'password': 'Another-strong-password-201!',
        })
        self.assertRedirects(login_response, reverse('dashboard'))

        self.client.logout()
        self.client.force_login(self.other_customer)
        invalid_response = self.client.post(reverse('password_change'), {
            'old_password': 'incorrect-current-password',
            'new_password1': 'Another-strong-password-201!',
            'new_password2': 'different-password-202!',
        })
        self.assertEqual(invalid_response.status_code, 200)
        self.assertContains(invalid_response, 'Your old password was entered incorrectly.')
        self.assertContains(invalid_response, 'The two password fields didn’t match.')

    @override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
    def test_password_reset_uses_secure_django_flow_without_email_enumeration(self):
        employee = User.objects.create_user(
            username='resetemployee',
            email='resetemployee@example.com',
            password='Old-employee-password-205!',
            is_staff=True,
        )
        TeamAdminAccount.objects.create(user=employee, must_change_password=False)

        response = self.client.post(reverse('password_reset'), {'email': employee.email})
        self.assertRedirects(response, reverse('password_reset_done'))
        self.assertEqual(len(mail.outbox), 1)
        reset_url = re.search(r'http://testserver(?P<path>/password/reset/\S+)', mail.outbox[0].body).group('path')
        confirmation = self.client.get(reset_url, follow=True)
        self.assertEqual(confirmation.status_code, 200)
        self.assertContains(confirmation, 'Set a new password')
        self.assertContains(confirmation, 'aria-label="Show new password"')
        self.assertContains(confirmation, 'aria-label="Show new password confirmation"')
        response = self.client.post(confirmation.request['PATH_INFO'], {
            'new_password1': 'Reset-employee-password-206!',
            'new_password2': 'Reset-employee-password-206!',
        })
        self.assertRedirects(response, reverse('password_reset_complete'))
        self.assertTrue(authenticate(username=employee.username, password='Reset-employee-password-206!'))
        expired_link = self.client.get(reset_url)
        self.assertContains(expired_link, 'This password reset link is invalid or has expired.')

        response = self.client.post(reverse('password_reset'), {'email': 'unknown@example.com'})
        self.assertRedirects(response, reverse('password_reset_done'))
        self.assertEqual(len(mail.outbox), 1)
        self.assertContains(self.client.get(reverse('password_reset_done')), 'same whether or not an account exists')

    def test_password_change_remains_csrf_protected(self):
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.customer)
        response = csrf_client.post(reverse('password_change'), {
            'old_password': 'Strong-test-pass-91',
            'new_password1': 'Another-strong-password-207!',
            'new_password2': 'Another-strong-password-207!',
        })
        self.assertEqual(response.status_code, 403)

    def test_past_booking_date_is_rejected(self):
        self.client.force_login(self.customer)
        response = self.client.post(reverse('booking_create', args=[self.listing.pk]), {
            'issue_description': 'Kitchen tap is leaking',
            'address': '12 Example Street',
            'locality': 'Central',
            'preferred_date': (date.today() - timedelta(days=1)).isoformat(),
            'preferred_time': time(10, 30).isoformat(),
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Booking.objects.exists())
        self.assertContains(response, 'Choose today or a future date.')

    def test_non_staff_cannot_open_admin_dashboard(self):
        self.client.force_login(self.customer)
        response = self.client.get(reverse('staff_dashboard'))
        self.assertEqual(response.status_code, 403)

    def test_public_pages_do_not_expose_admin_urls(self):
        pages = [
            reverse('home'), reverse('about'), reverse('service_list'),
            reverse('login'), reverse('register'),
        ]
        for page in pages:
            with self.subTest(page=page):
                response = self.client.get(page)
                self.assertEqual(response.status_code, 200)
                self.assertNotContains(response, '/admin/')
                self.assertContains(response, f'href="{reverse("staff_login")}"')
                self.assertNotContains(response, reverse('staff_dashboard'))

        for user, page in [
            (self.customer, reverse('dashboard')),
            (self.provider, reverse('dashboard')),
            (self.customer, reverse('booking_list')),
            (self.provider, reverse('booking_list')),
        ]:
            self.client.force_login(user)
            response = self.client.get(page)
            self.assertEqual(response.status_code, 200)
            self.assertNotContains(response, '/admin/')
            self.assertNotContains(response, f'href="{reverse("staff_login")}"')
            self.assertNotContains(response, reverse('staff_dashboard'))

    def test_staff_permissions_grant_only_their_customer_and_provider_pages(self):
        employee = User.objects.create_user(
            username='customer_provider_staff', password='Strong-test-pass-303', is_staff=True,
        )
        employee.user_permissions.add(
            Permission.objects.get(codename='view_profile'),
            Permission.objects.get(codename='view_providerprofile'),
        )
        self.client.force_login(employee)
        customers_response = self.client.get(reverse('staff_customers'))
        providers_response = self.client.get(reverse('staff_providers'))
        self.assertEqual(customers_response.status_code, 200)
        self.assertEqual(providers_response.status_code, 200)
        self.assertContains(customers_response, self.customer.username)
        self.assertContains(providers_response, self.provider.username)
        self.assertEqual(self.client.get(reverse('staff_bookings')).status_code, 403)

        for user in (self.customer, self.provider):
            self.client.force_login(user)
            for page in ('staff_customers', 'staff_providers'):
                self.assertEqual(self.client.get(reverse(page)).status_code, 403)
            dashboard_response = self.client.get(reverse('dashboard'))
            self.assertNotContains(dashboard_response, 'Staff Admin')

    def test_customer_and_provider_are_forbidden_from_admin_routes(self):
        for user in (self.customer, self.provider):
            self.client.force_login(user)
            self.assertEqual(self.client.get(reverse('staff_login')).status_code, 200)
            for route in ('staff_dashboard', 'team_admins'):
                response = self.client.get(reverse(route))
                self.assertEqual(response.status_code, 403)
            response = self.client.get(reverse('admin:core_booking_changelist'))
            self.assertEqual(response.status_code, 403)
            response = self.client.get(reverse('admin:login'))
            self.assertEqual(response.status_code, 403)

    def test_anonymous_staff_page_redirects_to_private_login(self):
        response = self.client.get(reverse('staff_bookings'))
        expected_url = f"{reverse('staff_login')}?next={reverse('staff_bookings')}"
        self.assertRedirects(response, expected_url)

    def test_anonymous_admin_request_uses_private_staff_login(self):
        response = self.client.get(reverse('admin:index'))
        expected_url = f"{reverse('staff_login')}?next={reverse('admin:index')}"
        self.assertRedirects(response, expected_url)

    def test_superuser_can_access_private_admin_directly(self):
        owner = User.objects.create_superuser(
            username='owner', email='owner@example.com', password='Strong-test-pass-110',
        )
        self.client.force_login(owner)
        self.assertEqual(self.client.get(reverse('admin:index')).status_code, 200)

    def test_staff_dashboard_shows_real_metrics_and_management_queues(self):
        staff_user = User.objects.create_user(
            username='staffadmin', password='Strong-test-pass-96', is_staff=True,
        )
        permission = Permission.objects.get(codename='view_findora_dashboard')
        staff_user.user_permissions.add(permission)
        staff_user.user_permissions.add(*Permission.objects.filter(
            codename__in=[
                'view_profile', 'view_providerprofile', 'view_booking', 'view_review',
                'view_complaint', 'view_category', 'view_servicelisting',
            ],
        ))
        pending_provider = User.objects.create_user(username='pendingprovider')
        ProviderProfile.objects.create(user=pending_provider, business_name='Awaiting Review')
        booking = Booking.objects.create(
            customer=self.customer, listing=self.listing, issue_description='Repair kitchen sink',
            address='12 Example Street', locality='Central',
            preferred_date=date.today() + timedelta(days=1), preferred_time=time(9),
            status=Booking.Status.PENDING,
        )
        Complaint.objects.create(
            submitted_by=self.customer, booking=booking,
            subject='Scheduling concern', message='Please help with the appointment.',
        )
        completed_booking = Booking.objects.create(
            customer=self.customer, listing=self.listing, issue_description='Repair bathroom tap',
            address='12 Example Street', locality='Central',
            preferred_date=date.today() + timedelta(days=2), preferred_time=time(10),
            status=Booking.Status.COMPLETED,
        )
        Review.objects.create(booking=completed_booking, rating=4, comment='Clear and helpful service')

        self.client.force_login(staff_user)
        response = self.client.get(reverse('staff_dashboard'))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['customer_count'], 2)
        self.assertEqual(response.context['provider_count'], 2)
        self.assertEqual(response.context['pending_provider_count'], 1)
        self.assertEqual(response.context['booking_count'], 2)
        self.assertEqual(response.context['completed_count'], 1)
        self.assertEqual(response.context['complaint_count'], 1)
        self.assertEqual(response.context['average_rating'], 4)
        self.assertContains(response, 'Awaiting Review')
        self.assertContains(response, 'Scheduling concern')
        self.assertContains(response, reverse('staff_bookings'))
        self.assertContains(response, reverse('staff_providers'))

    def test_staff_login_is_separate_and_rejects_public_accounts(self):
        response = self.client.post(reverse('staff_login'), {
            'username': self.customer.username,
            'password': 'Strong-test-pass-91',
        })
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('_auth_user_id', self.client.session)

        employee = User.objects.create_user(
            username='employee', password='Strong-test-pass-111', is_staff=True,
        )
        employee.user_permissions.add(Permission.objects.get(codename='view_profile'))
        response = self.client.post(reverse('staff_login'), {
            'username': employee.username,
            'password': 'Strong-test-pass-111',
            'next': 'https://example.invalid/',
        })
        self.assertRedirects(response, reverse('staff_customers'))

    def test_deactivated_employee_loses_access_and_cannot_be_reactivated_by_employee(self):
        owner = User.objects.create_superuser(
            username='owner', email='owner@example.com', password='Strong-test-pass-119',
        )
        employee = User.objects.create_user(
            username='employee', password='Strong-test-pass-120', is_staff=True,
        )
        permission = Permission.objects.get(codename='view_profile')
        employee.user_permissions.add(permission)
        TeamAdminAccount.objects.create(user=employee, must_change_password=False)
        employee_client = Client()
        employee_client.force_login(employee)

        self.client.force_login(owner)
        response = self.client.post(reverse('team_admin_update', args=[employee.pk]), {
            'permissions': [permission.pk],
        })
        self.assertRedirects(response, reverse('team_admins'))
        employee.refresh_from_db()
        self.assertFalse(employee.is_active)
        response = employee_client.get(reverse('staff_customers'))
        self.assertRedirects(response, reverse('staff_login') + '?next=' + reverse('staff_customers'))

    def test_employee_dashboard_permission_does_not_grant_record_access(self):
        employee = User.objects.create_user(
            username='analytics', password='Strong-test-pass-112', is_staff=True,
        )
        private_customer = User.objects.create_user(
            username='private_record_user_913', password='Strong-test-pass-118',
        )
        Profile.objects.create(user=private_customer, role=Profile.Role.CUSTOMER)
        employee.user_permissions.add(Permission.objects.get(codename='view_findora_dashboard'))
        TeamAdminAccount.objects.create(user=employee, must_change_password=False)
        self.client.force_login(employee)

        response = self.client.get(reverse('staff_dashboard'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Platform overview')
        self.assertNotContains(response, private_customer.username)
        self.assertEqual(self.client.get(reverse('staff_customers')).status_code, 403)
        self.assertEqual(self.client.get(reverse('staff_bookings')).status_code, 403)

    def test_category_management_persists_changes_and_rejects_slug_collisions(self):
        owner = User.objects.create_superuser(
            username='owner', email='owner@example.com', password='Strong-test-pass-113',
        )
        self.client.force_login(owner)
        response = self.client.post(reverse('staff_categories'), {
            'action': 'create',
            'name': 'Home Repair',
            'description': 'Repairs around the home',
            'icon': 'wrench',
            'is_active': 'on',
        })
        self.assertRedirects(response, reverse('staff_categories'))
        category = Category.objects.get(name='Home Repair')
        self.assertEqual(category.icon, 'wrench')

        response = self.client.post(reverse('staff_categories'), {
            'action': 'create',
            'name': 'Home-Repair',
            'description': 'Duplicate generated slug',
            'icon': '',
            'is_active': 'on',
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Category.objects.filter(name='Home-Repair').exists())

        response = self.client.post(reverse('staff_categories'), {
            'category_id': category.pk,
            'name': 'Home Services',
            'description': 'Updated category description',
            'icon': 'home',
            'is_active': '',
        })
        self.assertRedirects(response, reverse('staff_categories'))
        category.refresh_from_db()
        self.assertEqual(category.name, 'Home Services')
        self.assertEqual(category.icon, 'home')
        self.assertFalse(category.is_active)

    def test_listing_management_creates_and_updates_database_records(self):
        owner = User.objects.create_superuser(
            username='owner', email='owner@example.com', password='Strong-test-pass-114',
        )
        self.client.force_login(owner)
        response = self.client.post(reverse('staff_listings'), {
            'create-title': 'Admin created service',
            'create-description': 'A service managed in the private panel.',
            'create-provider': self.provider.pk,
            'create-category': self.category.pk,
            'create-service_area': 'North District',
            'create-price_from': '45.00',
            'create-is_active': 'on',
        })
        self.assertRedirects(response, reverse('staff_listings'))
        listing = ServiceListing.objects.get(title='Admin created service')

        response = self.client.post(reverse('staff_listing_edit', args=[listing.pk]), {
            'title': 'Updated service title',
            'description': 'Updated description.',
            'provider': self.provider.pk,
            'category': self.category.pk,
            'service_area': 'Central',
            'price_from': '55.00',
            'is_active': '',
        })
        self.assertRedirects(response, reverse('staff_listings'))
        listing.refresh_from_db()
        self.assertEqual(listing.title, 'Updated service title')
        self.assertFalse(listing.is_active)

    def test_provider_verification_and_account_controls_are_authorized(self):
        owner = User.objects.create_superuser(
            username='owner', email='owner@example.com', password='Strong-test-pass-115',
        )
        self.client.force_login(owner)
        profile = self.provider.provider_profile
        response = self.client.post(reverse('staff_providers'), {
            'provider_id': profile.pk,
            'action': 'unverify',
        })
        self.assertRedirects(response, reverse('staff_providers'))
        profile.refresh_from_db()
        self.assertFalse(profile.verified)
        self.assertTrue(self.provider.is_active)

        response = self.client.post(reverse('staff_providers'), {
            'provider_id': profile.pk,
            'action': 'deactivate',
        })
        self.assertRedirects(response, reverse('staff_providers'))
        self.provider.refresh_from_db()
        self.assertFalse(self.provider.is_active)

    def test_booking_admin_actions_enforce_workflow_and_record_history(self):
        owner = User.objects.create_superuser(
            username='owner', email='owner@example.com', password='Strong-test-pass-116',
        )
        booking = Booking.objects.create(
            customer=self.customer, listing=self.listing, issue_description='Fix a tap',
            address='Private address', locality='Central',
            preferred_date=date.today() + timedelta(days=1), preferred_time=time(9),
        )
        self.client.force_login(owner)

        response = self.client.post(reverse('staff_bookings'), {
            'booking_id': booking.pk,
            'status': Booking.Status.COMPLETED,
        })
        self.assertRedirects(response, reverse('staff_bookings'))
        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.PENDING)
        self.assertFalse(booking.status_history.exists())

        self.client.post(reverse('staff_bookings'), {
            'booking_id': booking.pk,
            'status': Booking.Status.ACCEPTED,
        })
        booking.refresh_from_db()
        history = booking.status_history.get()
        self.assertEqual(booking.status, Booking.Status.ACCEPTED)
        self.assertEqual(history.previous_status, Booking.Status.PENDING)
        self.assertEqual(history.new_status, Booking.Status.ACCEPTED)
        self.assertEqual(history.changed_by, owner)
        audit = owner.findora_admin_actions.get(object_type='core.booking', object_id=str(booking.pk))
        self.assertIn('status', audit.summary.lower())
        self.assertNotIn('Private address', audit.summary)

    def test_review_moderation_and_complaint_resolution_are_saved(self):
        owner = User.objects.create_superuser(
            username='owner', email='owner@example.com', password='Strong-test-pass-117',
        )
        booking = Booking.objects.create(
            customer=self.customer, listing=self.listing, issue_description='Completed repair',
            address='Private address', locality='Central',
            preferred_date=date.today() + timedelta(days=1), preferred_time=time(9),
            status=Booking.Status.COMPLETED,
        )
        review = Review.objects.create(booking=booking, rating=1, comment='Inappropriate text')
        complaint = Complaint.objects.create(
            submitted_by=self.customer, booking=booking, subject='Follow-up needed', message='Please review.',
        )
        self.client.force_login(owner)

        self.client.post(reverse('staff_reviews'), {'review_id': review.pk, 'action': 'hide'})
        review.refresh_from_db()
        self.assertFalse(review.is_public)

        self.client.post(reverse('staff_complaints'), {
            'complaint_id': complaint.pk,
            'status': Complaint.Status.RESOLVED,
            'resolution_notes': 'Reviewed and addressed with the provider.',
        })
        complaint.refresh_from_db()
        self.assertEqual(complaint.status, Complaint.Status.RESOLVED)
        self.assertEqual(complaint.resolution_notes, 'Reviewed and addressed with the provider.')

    def test_non_superuser_staff_requires_dashboard_permission(self):
        staff_user = User.objects.create_user(
            username='unprivilegedstaff', password='Strong-test-pass-97', is_staff=True,
        )
        self.client.force_login(staff_user)
        self.assertEqual(self.client.get(reverse('staff_dashboard')).status_code, 403)
        self.assertEqual(self.client.get(reverse('team_admins')).status_code, 403)
        self.assertEqual(self.client.get(reverse('booking_list')).status_code, 403)
        self.assertEqual(self.client.get(reverse('complaint_create')).status_code, 403)
        self.assertEqual(
            self.client.post(reverse('team_admin_update', args=[self.customer.pk])).status_code, 403,
        )
        self.assertEqual(
            self.client.post(reverse('team_admin_reset_password', args=[self.customer.pk])).status_code, 403,
        )

    def test_team_booking_access_requires_model_permission(self):
        teammate = User.objects.create_user(
            username='bookingviewer', password='Strong-test-pass-109', is_staff=True,
        )
        dashboard_permission = Permission.objects.get(codename='view_findora_dashboard')
        teammate.user_permissions.add(dashboard_permission)
        TeamAdminAccount.objects.create(user=teammate, must_change_password=False)
        self.client.force_login(teammate)
        self.assertEqual(self.client.get(reverse('booking_list')).status_code, 403)

        booking_permission = Permission.objects.get(codename='view_booking')
        teammate.user_permissions.add(booking_permission)
        self.assertEqual(self.client.get(reverse('booking_list')).status_code, 200)

    def test_owner_can_create_a_limited_team_administrator(self):
        owner = User.objects.create_superuser(
            username='owner', email='owner@example.com', password='Strong-test-pass-98',
        )
        permission = Permission.objects.get(codename='view_findora_dashboard')
        self.client.force_login(owner)
        response = self.client.post(reverse('team_admins'), {
            'username': 'teammate',
            'email': 'teammate@example.com',
            'password1': 'Strong-test-pass-99',
            'password2': 'Strong-test-pass-99',
            'permissions': [permission.pk],
        })
        self.assertRedirects(response, reverse('team_admins'))

        teammate = User.objects.get(username='teammate')
        self.assertTrue(teammate.is_staff)
        self.assertFalse(teammate.is_superuser)
        self.assertTrue(teammate.check_password('Strong-test-pass-99'))
        self.assertNotEqual(teammate.password, 'Strong-test-pass-99')
        self.assertEqual(list(teammate.user_permissions.all()), [permission])
        self.assertFalse(teammate.user_permissions.filter(codename__startswith='delete_').exists())
        self.assertFalse(teammate.user_permissions.filter(codename='add_booking').exists())
        self.assertTrue(teammate.team_admin_account.must_change_password)
        self.assertEqual(teammate.team_admin_account.created_by, owner)

    def test_team_admin_must_change_password_before_accessing_admin_pages(self):
        permission = Permission.objects.get(codename='view_findora_dashboard')
        teammate = User.objects.create_user(
            username='teammate', password='Strong-test-pass-100', is_staff=True,
        )
        teammate.user_permissions.add(permission)
        account = TeamAdminAccount.objects.create(user=teammate)
        self.client.force_login(teammate)

        response = self.client.get(reverse('staff_dashboard'))
        self.assertRedirects(response, reverse('team_admin_password_change'))
        response = self.client.post(reverse('team_admin_password_change'), {
            'old_password': 'Strong-test-pass-100',
            'new_password1': 'Strong-test-pass-101',
            'new_password2': 'Strong-test-pass-101',
        })
        self.assertRedirects(response, reverse('staff_dashboard'))
        account.refresh_from_db()
        teammate.refresh_from_db()
        self.assertFalse(account.must_change_password)
        self.assertTrue(teammate.check_password('Strong-test-pass-101'))
        self.assertEqual(self.client.get(reverse('staff_dashboard')).status_code, 200)
        self.assertEqual(self.client.get(reverse('admin:auth_user_changelist')).status_code, 403)

    def test_owner_can_reset_teammate_password_and_force_change(self):
        owner = User.objects.create_superuser(
            username='owner', email='owner@example.com', password='Strong-test-pass-102',
        )
        teammate = User.objects.create_user(
            username='teammate', password='Strong-test-pass-103', is_staff=True,
        )
        account = TeamAdminAccount.objects.create(user=teammate, must_change_password=False)
        self.client.force_login(owner)

        response = self.client.post(reverse('team_admin_reset_password', args=[teammate.pk]), {
            'new_password1': 'Strong-test-pass-104',
            'new_password2': 'Strong-test-pass-104',
        })
        self.assertRedirects(response, reverse('team_admins'))
        account.refresh_from_db()
        teammate.refresh_from_db()
        self.assertTrue(account.must_change_password)
        self.assertTrue(teammate.check_password('Strong-test-pass-104'))

    def test_team_permissions_cannot_be_escalated_outside_findora_models(self):
        owner = User.objects.create_superuser(
            username='owner', email='owner@example.com', password='Strong-test-pass-105',
        )
        teammate = User.objects.create_user(
            username='teammate', password='Strong-test-pass-106', is_staff=True,
        )
        account = TeamAdminAccount.objects.create(user=teammate)
        group = Group.objects.create(name='Unexpected elevated group')
        teammate.groups.add(group)
        user_content_type = ContentType.objects.get_for_model(User)
        user_permission = Permission.objects.create(
            codename='test_manage_users', name='Can test manage users', content_type=user_content_type,
        )

        self.client.force_login(owner)
        response = self.client.post(reverse('team_admin_update', args=[teammate.pk]), {
            'is_active': 'on',
            'permissions': [user_permission.pk],
        })
        self.assertRedirects(response, reverse('team_admins'))
        self.assertFalse(teammate.user_permissions.filter(pk=user_permission.pk).exists())
        self.assertTrue(teammate.groups.filter(pk=group.pk).exists())

        dashboard_permission = Permission.objects.get(codename='view_findora_dashboard')
        response = self.client.post(reverse('team_admin_update', args=[teammate.pk]), {
            'is_active': 'on',
            'permissions': [dashboard_permission.pk],
        })
        self.assertRedirects(response, reverse('team_admins'))
        self.assertFalse(teammate.groups.exists())
        self.assertTrue(account.user.is_active)

        self.client.post(reverse('team_admin_update', args=[teammate.pk]), {
            'permissions': [],
        })
        account.user.refresh_from_db()
        self.assertFalse(account.user.is_active)
        self.assertFalse(account.user.user_permissions.exists())

        self.client.post(reverse('team_admin_update', args=[teammate.pk]), {
            'is_active': 'on',
            'permissions': [dashboard_permission.pk],
        })
        account.user.refresh_from_db()
        self.assertTrue(account.user.is_active)

    def test_team_management_cannot_target_superuser_accounts(self):
        owner = User.objects.create_superuser(
            username='owner', email='owner@example.com', password='Strong-test-pass-107',
        )
        TeamAdminAccount.objects.create(user=owner)
        self.client.force_login(owner)
        self.assertEqual(
            self.client.post(reverse('team_admin_update', args=[owner.pk])).status_code, 404,
        )
        self.assertEqual(
            self.client.post(reverse('team_admin_reset_password', args=[owner.pk])).status_code, 404,
        )

    def test_customer_cannot_review_an_incomplete_booking(self):
        booking = Booking.objects.create(
            customer=self.customer, listing=self.listing, issue_description='Repair tap',
            address='12 Example Street', locality='Central',
            preferred_date=date.today() + timedelta(days=1), preferred_time=time(9),
        )
        self.client.force_login(self.customer)
        response = self.client.get(reverse('review_create', args=[booking.pk]))
        self.assertEqual(response.status_code, 404)

    def test_provider_cannot_submit_customer_booking_request(self):
        self.client.force_login(self.provider)
        response = self.client.get(reverse('booking_create', args=[self.listing.pk]))
        self.assertEqual(response.status_code, 404)

    def test_provider_can_edit_only_their_own_listing(self):
        self.client.force_login(self.provider)
        self.assertEqual(self.client.get(reverse('listing_update', args=[self.listing.pk])).status_code, 200)
        self.client.force_login(self.other_customer)
        self.assertEqual(self.client.get(reverse('listing_update', args=[self.listing.pk])).status_code, 404)

    def test_notifications_are_only_marked_read_by_post_action(self):
        notification = Notification.objects.create(recipient=self.customer, message='Your booking was accepted.')
        self.client.force_login(self.customer)
        self.client.get(reverse('notifications'))
        notification.refresh_from_db()
        self.assertFalse(notification.is_read)
        response = self.client.post(reverse('mark_notifications_read'))
        self.assertRedirects(response, reverse('notifications'))
        notification.refresh_from_db()
        self.assertTrue(notification.is_read)
