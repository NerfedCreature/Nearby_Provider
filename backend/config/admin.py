from django_otp.admin import OTPAdminSite


class SecureAdminSite(OTPAdminSite):
    """The admin, open only after a password and an authenticator code."""
    site_header = site_title = "Nearby Provider admin"
    index_title = "Verification and management"

    def __init__(self, name="admin"):
        super().__init__(name)
