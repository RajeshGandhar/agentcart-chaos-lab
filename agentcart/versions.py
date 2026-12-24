"""Every protocol version and commit this project is pinned to, in one place."""

UCP_VERSION = "2026-08-25"  # newest tagged UCP release on 2026-12-24
UCP_TAG = "v2026-08-25"
UCP_COMMIT = "87dd4b1fcff9105d68173120897237fa784c74ef"
UCP_REPO = "https://github.com/Universal-Commerce-Protocol/ucp"

AP2_VERSION = "0.2.0"
AP2_COMMIT = "e1ea56db72a6385bce3e5c1112b3a56ce60acb43"  # main, v0.2.0 plus packaging fixes
AP2_REPO = "https://github.com/google-agentic-commerce/AP2"

CONFORMANCE_COMMIT = "c30531e47498c2c2ffc34b084e659d80e102add0"  # 2026-12-21
CONFORMANCE_REPO = "https://github.com/Universal-Commerce-Protocol/conformance"

# The official UCP sample shop. The adapter is tried on a local copy of it.
SAMPLES_COMMIT = "63b930a220d00c5837e237be2e88849371462fe0"  # 2026-12-15, speaks UCP 2026-04-08
SAMPLES_REPO = "https://github.com/Universal-Commerce-Protocol/samples"

AP2_CAPABILITY = "dev.ucp.common.payment.ap2_mandate"


def as_dict() -> dict[str, str]:
    return {k: v for k, v in globals().items() if k.isupper() and isinstance(v, str)}
