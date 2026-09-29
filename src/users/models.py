from django.db import models
from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin

from core.models import BaseModel


class UserManager(BaseUserManager):

    def create_user(self, email, password, **extras):
        if not email:
            raise ValueError("Email is required")
        email = self.normalize_email(email)
        user = self.model(email=email, **extras)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password, **extras):
        extras.setdefault("is_staff", True)
        extras.setdefault("is_superuser", True)
        return self.create_user(email, password, **extras)


class User(AbstractBaseUser, PermissionsMixin, BaseModel):
    email       = models.EmailField(unique=True)
    name        = models.CharField(max_length=200, blank=True)
    bio         = models.TextField(blank=True)
    avatar_url  = models.URLField(blank=True, max_length=500)
    is_active   = models.BooleanField(default=True)
    is_staff    = models.BooleanField(default=False)

    USERNAME_FIELD  = "email"
    REQUIRED_FIELDS = []
    objects         = UserManager()

    def __str__(self):
        return self.email

    @property
    def display_name(self):
        """How a person is named anywhere one is shown — a thread's speaker,
        an event's actor, a team roster. One place decides, so a user with no
        name set never renders as an empty string."""
        return self.name or self.email

    def get_full_name(self):
        return self.name

    def get_short_name(self):
        return self.name or self.email.split('@')[0]
