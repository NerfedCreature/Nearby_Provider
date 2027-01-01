import uuid

from django.conf import settings
from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import Q

validate_bd_phone = RegexValidator(r"^\+8801[0-9]{9}\Z", "Use the form +8801XXXXXXXXX.")
# Short codes like 999 are allowed here
validate_public_number = RegexValidator(r"^\+?[0-9][0-9 -]{1,17}[0-9]\Z", "Use digits only, like 999 or 02-12345678.")


class UserManager(BaseUserManager):
    def create_user(self, phone=None, email=None, password=None, **extra):
        if not phone and not email:
            raise ValueError("A user needs a phone number or an email address.")
        user = self.model(phone=phone, email=email, **extra)
        user.set_password(password)  # None gives an unusable password
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password, **extra):
        return self.create_user(email=email, password=password, is_staff=True, is_superuser=True, **extra)


class User(AbstractBaseUser, PermissionsMixin):
    phone = models.CharField(max_length=14, unique=True, null=True, blank=True, validators=[validate_bd_phone])
    email = models.EmailField(unique=True, null=True, blank=True)
    name = models.CharField(max_length=100, blank=True)
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = UserManager()

    # Admins log in to /admin/ with email and password.
    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(phone__isnull=False) | Q(email__isnull=False),
                name="user_has_phone_or_email",
            ),
        ]

    def clean(self):
        # Not calling super(): it would turn a missing email into the text "None".
        self._tidy()

    def save(self, *args, **kwargs):
        self._tidy()
        super().save(*args, **kwargs)

    def _tidy(self):
        # Empty text must become NULL, or two users without a phone would clash.
        self.phone = self.phone or None
        self.email = self.email.strip().lower() if self.email else None

    def __str__(self):
        return self.name or f"User {self.pk}"


class LoginCode(models.Model):
    """One login code, sent by email or SMS. Rows older than a day are deleted when a new code is made."""
    sent_to = models.CharField(max_length=254, db_index=True)  # an email address or +8801XXXXXXXXX
    code_hash = models.CharField(max_length=64)
    ip = models.GenericIPAddressField(null=True, blank=True)
    tries = models.PositiveSmallIntegerField(default=0)
    used = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)


class Category(models.Model):
    name_en = models.CharField(max_length=100, unique=True)
    name_bn = models.CharField(max_length=100, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name_en"]
        verbose_name_plural = "categories"

    def __str__(self):
        return self.name_en


class Area(models.Model):
    class Level(models.TextChoices):
        DIVISION = "division", "Division"
        DISTRICT = "district", "District"
        THANA = "thana", "Thana or upazila"
        AREA = "area", "Area"

    name_en = models.CharField(max_length=100)
    name_bn = models.CharField(max_length=100, blank=True)
    level = models.CharField(max_length=10, choices=Level.choices)
    parent = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="children")
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name_en"]
        constraints = [
            models.UniqueConstraint(fields=["parent", "name_en"], name="area_name_once_per_parent"),
            # NULL parents never match each other, so divisions need their own rule.
            models.UniqueConstraint(fields=["name_en"], condition=Q(parent__isnull=True), name="division_name_once"),
        ]

    def __str__(self):
        return self.name_en


class ProviderQuerySet(models.QuerySet):
    def published(self):
        """Every public page starts here."""
        return self.filter(status=Provider.Status.PUBLISHED)


class Provider(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        FOLLOW_UP = "follow_up", "Follow up"
        PUBLISHED = "published", "Published"
        SUSPENDED = "suspended", "Suspended"
        REJECTED = "rejected", "Rejected"
        REMOVED = "removed", "Removed"

    class Relation(models.TextChoices):
        CUSTOMER = "customer", "Used their service"
        NEIGHBOR = "neighbor", "Neighbor or friend"
        SELF = "self", "I am the provider"

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    display_name = models.CharField(max_length=100)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True)
    categories = models.ManyToManyField(Category, related_name="providers")
    # Where they are based. Search uses "areas": every place they serve, the base included.
    base_area = models.ForeignKey(Area, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    areas = models.ManyToManyField(Area, related_name="providers", blank=True)
    shop_address = models.CharField(max_length=200, blank=True)
    # Typed by a contributor in "Area not listed". Never show it publicly.
    suggested_area = models.CharField(max_length=100, blank=True)
    relation = models.CharField(max_length=10, choices=Relation.choices, blank=True)
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="submissions"
    )
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="verifications"
    )
    verified_at = models.DateTimeField(null=True, blank=True)
    consent_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = ProviderQuerySet.as_manager()

    class Meta:
        ordering = ["display_name"]

    def __str__(self):
        return self.display_name


class ProviderPhone(models.Model):
    # Public pages must never load this table.
    provider = models.ForeignKey(Provider, on_delete=models.CASCADE, related_name="phones")
    number = models.CharField(max_length=14, unique=True, validators=[validate_bd_phone])
    is_primary = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["provider"], condition=Q(is_primary=True), name="one_primary_phone"),
        ]

    def __str__(self):
        # No number here: __str__ ends up in logs and error messages.
        return f"Phone {self.pk} of provider {self.provider_id}"


class Submission(models.Model):
    """One use of the "Add a provider" form. Counts towards the daily limit, also when the number was already known."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["user", "created_at"])]


class PhoneReveal(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reveals")
    provider = models.ForeignKey(Provider, on_delete=models.CASCADE, related_name="reveals")
    ip = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["user", "created_at"])]


class Report(models.Model):
    provider = models.ForeignKey(Provider, on_delete=models.CASCADE, related_name="reports")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reports")
    reason = models.TextField(max_length=500)
    resolved = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)


class EmergencyContact(models.Model):
    """An official public number, shown to everyone. Never put a private person's or a provider's number here."""
    name = models.CharField(max_length=100)
    number = models.CharField(max_length=20, validators=[validate_public_number], help_text="Like 999 or 02-12345678.")
    details = models.CharField(max_length=200, blank=True, help_text="What it is for, and the place if it is a local number.")
    position = models.PositiveSmallIntegerField(default=10, help_text="Smaller numbers come first in the list.")
    is_active = models.BooleanField(default=True, help_text="Untick to hide it from the site.")

    class Meta:
        ordering = ["position", "name"]

    def __str__(self):
        return self.name

    @property
    def tel(self):
        """The number for a call link, without spaces and dashes."""
        return self.number.replace(" ", "").replace("-", "")
