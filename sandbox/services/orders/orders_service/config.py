from sandbox_common.config import ServiceSettings


class OrdersSettings(ServiceSettings):
    database_url: str = "postgresql://orders:orders@localhost:55432/orders"
    payments_url: str = "http://localhost:8083"

    # Must stay below the gateway's timeout to orders (5s), so a payments timeout surfaces
    # as a clear 504 from orders and not as a vague gateway timeout. See "timeout budgets".
    payments_timeout_s: float = 2.0

    # A small pool on purpose: it's what makes the pool-exhaustion scenario realistic.
    pool_min_size: int = 1
    pool_max_size: int = 5
    pool_acquire_timeout_s: float = 2.0

    slow_query_threshold_s: float = 0.5
