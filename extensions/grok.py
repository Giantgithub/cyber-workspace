"""Compatibility entry point for existing v0.3 rosters."""

from extensions import agent


def convert(data, role):
    return agent.convert(data, role, prefix="grok")


def main():
    agent.main(prefix="grok")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        raise SystemExit("Delivery failed: " + str(getattr(exc, "code", type(exc).__name__)))
