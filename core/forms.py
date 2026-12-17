import re
from pathlib import Path

from django import forms
from django.contrib.auth import password_validation
from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm, SetPasswordForm, UserCreationForm
from django.contrib.auth.models import User
from django.contrib.auth.models import Permission
from django.contrib.auth.password_validation import MinimumLengthValidator
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.utils import timezone
from django.utils.text import slugify

from .models import Booking, Category, Complaint, Profile, ProviderProfile, Review, ServiceListing


class IndianPhoneField(forms.CharField):
    def __init__(self, **kwargs):
        kwargs.setdefault('label', 'Phone Number')
        attrs = {
            'type': 'tel',
            'inputmode': 'tel',
            'autocomplete': 'tel',
            'pattern': r'(?:\+91[ -]?)?[6-9][0-9]{4}[ -]?[0-9]{5}',
            'placeholder': '98765 43210',
            'maxlength': '18',
        }
        attrs.update(kwargs.pop('widget_attrs', {}))
        super().__init__(
            max_length=18,
            error_messages={'invalid': 'Enter a valid Indian mobile number.'},
            widget=forms.TextInput(attrs=attrs),
            **kwargs,
        )

    def to_python(self, value):
        value = super().to_python(value)
        if value in self.empty_values:
            return ''
        compact = re.sub(r'[\s-]', '', value)
        if compact.startswith('+91'):
            compact = compact[3:]
        elif compact.startswith('91') and len(compact) == 12:
            compact = compact[2:]
        if not re.fullmatch(r'[6-9][0-9]{9}', compact):
            raise forms.ValidationError('Enter a valid Indian mobile number.')
        return f'+91 {compact[:5]} {compact[5:]}'


class ProfilePictureField(forms.ImageField):
    max_size = 5 * 1024 * 1024
    allowed_extensions = {
        'JPEG': {'.jpg', '.jpeg'},
        'PNG': {'.png'},
        'WEBP': {'.webp'},
    }

    def __init__(self, *args, **kwargs):
        error_messages = kwargs.pop('error_messages', {})
        error_messages.setdefault(
            'invalid_image',
            'Upload a valid JPG, JPEG, PNG, or WebP image.',
        )
        super().__init__(*args, error_messages=error_messages, **kwargs)

    def to_python(self, data):
        if data and getattr(data, 'size', 0) > self.max_size:
            raise forms.ValidationError('Choose an image no larger than 5 MB.')
        image = super().to_python(data)
        if image is None:
            return None

        image_format = getattr(getattr(image, 'image', None), 'format', None)
        extension = Path(image.name or '').suffix.lower()
        if image_format not in self.allowed_extensions or extension not in self.allowed_extensions[image_format]:
            raise forms.ValidationError('Upload a valid JPG, JPEG, PNG, or WebP image.')
        return image


TEAM_PERMISSION_MODELS = (
    'profile', 'providerprofile', 'category', 'servicelisting',
    'booking', 'review', 'complaint', 'notification',
)


def team_permission_queryset():
    return Permission.objects.filter(
        content_type__app_label='core',
        content_type__model__in=TEAM_PERMISSION_MODELS,
    ).filter(
        Q(codename__startswith='view_') |
        Q(codename__startswith='add_') |
        Q(codename__startswith='change_')
    ).order_by('content_type__model', 'codename')


class TeamAdminCreateForm(UserCreationForm):
    email = forms.EmailField(required=False)
    permissions = forms.ModelMultipleChoiceField(
        queryset=team_permission_queryset(),
        required=False,
        widget=forms.CheckboxSelectMultiple,
        help_text='Only selected Findora model permissions will be granted. Team accounts cannot manage other administrator accounts.',
    )

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ('username', 'email', 'permissions')


class TeamAdminUpdateForm(forms.Form):
    is_active = forms.BooleanField(required=False, label='Account is active')
    permissions = forms.ModelMultipleChoiceField(
        queryset=team_permission_queryset(),
        required=False,
        widget=forms.CheckboxSelectMultiple,
        help_text='Uncheck permissions to revoke access.',
    )


class TeamAdminPasswordResetForm(SetPasswordForm):
    pass


class TeamAdminPasswordChangeForm(PasswordChangeForm):
    pass


class StaffLoginForm(AuthenticationForm):
    username = forms.CharField(widget=forms.TextInput(attrs={'autocomplete': 'username', 'autofocus': True}))
    password = forms.CharField(widget=forms.PasswordInput(attrs={'autocomplete': 'current-password'}))


class StaffProfileForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ('first_name', 'last_name', 'email')


class CategoryAdminForm(forms.ModelForm):
    class Meta:
        model = Category
        fields = ('name', 'description', 'icon', 'is_active')

    def clean_name(self):
        name = self.cleaned_data['name'].strip()
        if not self.instance.pk or not self.instance.slug:
            generated_slug = slugify(name)
            if generated_slug and Category.objects.filter(slug=generated_slug).exclude(pk=self.instance.pk).exists():
                raise forms.ValidationError('Another category already uses a matching URL slug.')
        return name


class ComplaintAdminForm(forms.ModelForm):
    class Meta:
        model = Complaint
        fields = ('status', 'resolution_notes')
        widgets = {'resolution_notes': forms.Textarea(attrs={'rows': 3})}


class ListingAdminForm(forms.ModelForm):
    class Meta:
        model = ServiceListing
        fields = ('title', 'description', 'provider', 'category', 'service_area', 'price_from', 'is_active')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['provider'].queryset = User.objects.filter(
            profile__role=Profile.Role.PROVIDER,
        ).order_by('username')


class SignupForm(UserCreationForm):
    username = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={'autocomplete': 'username'}),
    )
    email = forms.EmailField()
    phone = IndianPhoneField()
    first_name = forms.CharField(max_length=150)
    last_name = forms.CharField(max_length=150, required=False)
    role = forms.ChoiceField(
        choices=(
            (Profile.Role.CUSTOMER, Profile.Role.CUSTOMER.label),
            (Profile.Role.PROVIDER, Profile.Role.PROVIDER.label),
        ),
        widget=forms.Select(attrs={'data-registration-role': 'true'}),
    )
    service_category = forms.ModelChoiceField(
        queryset=Category.objects.none(),
        required=False,
        label='Service Category',
        empty_label='Select a service category',
        widget=forms.Select(attrs={
            'data-provider-field': 'true',
            'data-provider-required': 'true',
        }),
    )
    skills = forms.CharField(
        required=False,
        max_length=1000,
        label='Skills',
        help_text=(
            'Required for service providers. Enter skills separated by commas or new lines, '
            'such as house wiring, fan installation, or switch repair.'
        ),
        widget=forms.Textarea(attrs={
            'rows': 3,
            'placeholder': 'House wiring, fan installation, switch repair',
            'data-provider-field': 'true',
            'data-provider-required': 'true',
        }),
    )
    service_location = forms.CharField(
        required=False,
        max_length=120,
        label='Service Location',
        widget=forms.TextInput(attrs={
            'placeholder': 'City or town',
            'data-provider-field': 'true',
            'data-provider-required': 'true',
        }),
    )
    service_area = forms.CharField(
        required=False,
        max_length=255,
        label='Service Area',
        widget=forms.TextInput(attrs={
            'placeholder': 'Specific locality',
            'data-provider-field': 'true',
            'data-provider-required': 'true',
        }),
    )
    experience_years = forms.IntegerField(
        required=False,
        min_value=0,
        max_value=32767,
        label='Experience (Years)',
        widget=forms.NumberInput(attrs={
            'min': 0,
            'data-provider-field': 'true',
        }),
    )

    class Meta(UserCreationForm.Meta):
        model = User
        fields = (
            'username', 'first_name', 'last_name', 'email', 'phone', 'role',
            'service_category', 'skills', 'service_location', 'service_area',
            'experience_years',
        )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['password1'].help_text = ''
        self.fields['service_category'].queryset = Category.objects.filter(
            name__in=(
                'Electrician', 'Plumber', 'Carpenter', 'Mechanic',
                'House Cleaner', 'Other',
            ),
            is_active=True,
        ).order_by('name')

    def validate_password_for_user(self, user, password_field_name='password2'):
        password = self.cleaned_data.get(password_field_name)
        if password:
            try:
                password_validation.validate_password(
                    password,
                    user,
                    password_validators=[MinimumLengthValidator(min_length=8)],
                )
            except ValidationError as error:
                self.add_error(password_field_name, error)

    def _get_validation_exclusions(self):
        exclude = super()._get_validation_exclusions()
        # Django's built-in User validator rejects the broader username characters allowed here.
        exclude.add('username')
        return exclude

    def clean(self):
        cleaned_data = super().clean()
        if cleaned_data.get('role') == Profile.Role.PROVIDER:
            required_provider_fields = (
                ('service_category', 'Choose a service category to register as a service provider.'),
                ('service_location', 'Enter a city or town for your service location.'),
                ('service_area', 'Enter a specific locality for your service area.'),
            )
            for field_name, error_message in required_provider_fields:
                if not cleaned_data.get(field_name):
                    self.add_error(field_name, error_message)

            skills = cleaned_data.get('skills', '')
            normalized_skills = []
            seen_skills = set()
            for skill in skills.replace('\r', '').split(','):
                for entry in skill.split('\n'):
                    entry = entry.strip()
                    if entry and entry.casefold() not in seen_skills:
                        normalized_skills.append(entry)
                        seen_skills.add(entry.casefold())

            if not normalized_skills:
                self.add_error('skills', 'Add at least one skill to register as a service provider.')
            else:
                skills_value = ', '.join(normalized_skills)
                if len(skills_value) > 1000:
                    self.add_error('skills', 'Keep your skills to 1000 characters or fewer.')
                else:
                    cleaned_data['skills'] = skills_value
            for field_name in ('service_location', 'service_area'):
                if cleaned_data.get(field_name):
                    cleaned_data[field_name] = cleaned_data[field_name].strip()
        return cleaned_data

    def clean_username(self):
        username = self.cleaned_data['username']
        if User.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError('That username is already taken. Please choose another.')
        return username

    def clean_email(self):
        email = self.cleaned_data['email']
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError('An account with this email already exists.')
        return email


class ProfileForm(forms.Form):
    first_name = forms.CharField(max_length=150)
    last_name = forms.CharField(max_length=150, required=False)
    email = forms.EmailField()
    phone = IndianPhoneField()
    profile_picture = ProfilePictureField(
        required=False,
        widget=forms.ClearableFileInput(attrs={
            'accept': 'image/jpeg,image/png,image/webp',
            'class': 'sr-only profile-picture-input',
            'data-profile-picture-input': 'true',
        }),
    )

    def __init__(self, *args, user, profile, provider_profile=None, **kwargs):
        self.user = user
        self.profile = profile
        self.provider_profile = provider_profile
        initial = {
            'first_name': user.first_name,
            'last_name': user.last_name,
            'email': user.email,
            'phone': profile.phone,
        }
        initial.update(kwargs.pop('initial', {}))
        super().__init__(*args, initial=initial, **kwargs)

        if provider_profile is not None:
            category_queryset = Category.objects.filter(is_active=True)
            if provider_profile.category_id:
                category_queryset = Category.objects.filter(
                    Q(is_active=True) | Q(pk=provider_profile.category_id),
                )
            self.fields['service_category'] = forms.ModelChoiceField(
                queryset=category_queryset.order_by('name'),
                required=False,
                label='Service Category',
                empty_label='Select a service category',
            )
            self.fields['skills'] = forms.CharField(
                required=False,
                max_length=1000,
                widget=forms.Textarea(attrs={'rows': 3}),
            )
            self.fields['service_location'] = forms.CharField(
                required=False,
                max_length=120,
                label='Service Location',
            )
            self.fields['service_area'] = forms.CharField(
                required=False,
                max_length=255,
                label='Service Area',
            )
            self.fields['experience_years'] = forms.IntegerField(
                required=False,
                min_value=0,
                max_value=32767,
                label='Experience (Years)',
            )
            self.initial.update({
                'service_category': provider_profile.category_id,
                'skills': provider_profile.skills,
                'service_location': profile.locality,
                'service_area': provider_profile.service_areas,
                'experience_years': provider_profile.experience_years,
            })

    def clean_email(self):
        email = self.cleaned_data['email']
        if User.objects.filter(email__iexact=email).exclude(pk=self.user.pk).exists():
            raise forms.ValidationError('An account with this email already exists.')
        return email

    def clean_skills(self):
        return self.cleaned_data.get('skills', '').strip()

    def save(self):
        self.user.first_name = self.cleaned_data['first_name']
        self.user.last_name = self.cleaned_data['last_name']
        self.user.email = self.cleaned_data['email']
        self.user.save(update_fields=['first_name', 'last_name', 'email'])

        self.profile.phone = self.cleaned_data['phone']
        if self.provider_profile is not None:
            self.profile.locality = self.cleaned_data.get('service_location', '').strip()
        if self.cleaned_data.get('profile_picture') is not None:
            self.profile.profile_picture = self.cleaned_data['profile_picture']
        self.profile.save()

        if self.provider_profile is not None:
            self.provider_profile.category = self.cleaned_data.get('service_category')
            self.provider_profile.skills = self.cleaned_data.get('skills', '')
            self.provider_profile.service_areas = self.cleaned_data.get('service_area', '').strip()
            self.provider_profile.experience_years = self.cleaned_data.get('experience_years') or 0
            self.provider_profile.save()
        return self.profile


class ProviderProfileForm(forms.ModelForm):
    class Meta:
        model = ProviderProfile
        fields = ('business_name', 'bio', 'skills', 'experience_years', 'service_areas', 'availability')
        widgets = {'bio': forms.Textarea(attrs={'rows': 4})}


class ServiceListingForm(forms.ModelForm):
    class Meta:
        model = ServiceListing
        fields = ('category', 'title', 'description', 'service_area', 'price_from')
        widgets = {'description': forms.Textarea(attrs={'rows': 4})}


class BookingForm(forms.ModelForm):
    contact_phone = IndianPhoneField(label='Contact Number')

    class Meta:
        model = Booking
        fields = (
            'issue_description', 'address', 'contact_phone', 'locality',
            'preferred_date', 'preferred_time',
        )
        widgets = {
            'issue_description': forms.Textarea(attrs={'rows': 4}),
            'preferred_date': forms.DateInput(attrs={'type': 'date'}),
            'preferred_time': forms.TimeInput(attrs={'type': 'time'}),
        }

    def clean_preferred_date(self):
        preferred_date = self.cleaned_data['preferred_date']
        if preferred_date < timezone.localdate():
            raise forms.ValidationError('Choose today or a future date.')
        return preferred_date


class ReviewForm(forms.ModelForm):
    class Meta:
        model = Review
        fields = ('rating', 'comment')
        widgets = {'rating': forms.Select(choices=[(n, f'{n} / 5') for n in range(1, 6)]),
                   'comment': forms.Textarea(attrs={'rows': 3})}


class ComplaintForm(forms.ModelForm):
    class Meta:
        model = Complaint
        fields = ('booking', 'subject', 'message')
        widgets = {'message': forms.Textarea(attrs={'rows': 4})}
