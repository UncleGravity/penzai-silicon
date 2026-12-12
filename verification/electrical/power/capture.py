"""Run the production IR capture against the verified local current and capacitance profiles."""

from core import ir
from models import verify_models

if __name__ == "__main__":
    verify_models()
    ir.main()
