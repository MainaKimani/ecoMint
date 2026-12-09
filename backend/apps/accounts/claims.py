"""JWT claim names, kept import-free so permission checks can load during DRF start-up."""

# Set only on tokens issued after a TOTP or recovery code was checked.
TWO_FACTOR_CLAIM = "2fa"
