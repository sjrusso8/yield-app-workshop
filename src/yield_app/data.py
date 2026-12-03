"""All warehouse reads. The only module that knows which identity queries run as.

cp-0 stub. Demo 4 writes table() live, then pulls the rest from cp-2:
    git checkout cp-2 -- src/yield_app/data.py
"""


def table(settings_dict: dict, key: str) -> str:
    """Fully qualified, backtick-quoted name. `1dp_mfg_sbx` starts with a digit, so always quote."""
    raise NotImplementedError
