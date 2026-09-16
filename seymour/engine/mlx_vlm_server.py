"""Seymour's launch entry for the mlx-vlm server child.

`python -m seymour.engine.mlx_vlm_server <mlx_vlm server args>` is what
engine/mlx.py runs instead of `python -m mlx_vlm server`. It exists for
one reason: patches that must be in place BEFORE mlx-vlm imports a model
— today the n-gram-table SSD offload (ple_ssd.py), which is mandatory
for the qwen4_exp architecture and inert for everything else. Nothing
in the installed mlx-vlm is edited; a Seymour update or a mlx-vlm
update cannot leave a half-patched package behind.

The child is otherwise exactly upstream's server: same flags, same
OpenAI-compatible routes, same MTP drafting, same timings dialect the
adapter reads.
"""

import logging
import os
import sys


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-8s %(name)s: %(message)s")
    from seymour.engine import ple_ssd
    if ple_ssd.install_from_env():
        logging.getLogger("seymour.mlx_vlm_server").info(
            "n-gram table offload active for %s", os.environ.get(ple_ssd.ENV_PATH))
    from mlx_vlm.server import main as serve
    # argparse reads sys.argv[1:]; leave them exactly as passed.
    sys.argv[0] = "mlx_vlm.server"
    serve()


if __name__ == "__main__":
    main()
