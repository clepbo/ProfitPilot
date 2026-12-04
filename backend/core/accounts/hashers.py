"""Password hashing parameters sized for small server instances.

Django's default Argon2 settings use 100 MiB of memory and 8 lanes per hash.
On a free or small instance (a fraction of one CPU) that made every sign-in
take two to three seconds and could push a 512 MB instance towards its memory
limit. These parameters are the OWASP Password Storage Cheat Sheet's
recommended Argon2id configuration (19 MiB, 2 iterations, 1 lane), which is
still memory-hard and far beyond what offline cracking can brute-force cheaply.

The algorithm name stays "argon2", so existing hashes keep verifying; Django
re-hashes them with these parameters on the user's next successful sign-in.
"""

from django.contrib.auth.hashers import Argon2PasswordHasher


class TunedArgon2PasswordHasher(Argon2PasswordHasher):
    time_cost = 2
    memory_cost = 19 * 1024  # KiB
    parallelism = 1
