from sandbox_common.config import ServiceSettings


class PaymentsSettings(ServiceSettings):
    # Normal round trip to the external provider, picked at random per charge.
    provider_min_latency_s: float = 0.03
    provider_max_latency_s: float = 0.12
    # Above this, the provider is considered slow and we log a warning.
    slow_provider_threshold_s: float = 1.0
    # The provider refuses single charges above this amount (in currency units, not cents).
    max_charge_amount: float = 10_000
    # The provider's rate limit for our account: a steady rate with a small burst allowance.
    # Normal checkout traffic (about 4 charges/s) stays well below it.
    provider_rate_limit_per_s: float = 6
    provider_rate_burst: int = 8
