"""Fetch the official AP2 SDK at the pinned commit into .cache/, for tests/test_ap2_interop.py."""

from common import fetch

from agentcart.versions import AP2_COMMIT, AP2_REPO

if __name__ == "__main__":
    print(fetch(AP2_REPO, AP2_COMMIT, "ap2"))
