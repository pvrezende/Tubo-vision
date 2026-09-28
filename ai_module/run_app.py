from __future__ import annotations

import argparse
import os


def parse_args():
    parser = argparse.ArgumentParser(description="TuboVision - Sistema de visão multi-linha")
    parser.add_argument("--line", "--linha", dest="line_number", type=int, default=None, help="Número da linha/esteira. Ex.: 1 ou 2")
    parser.add_argument("--instance-id", dest="instance_id", default=None, help="ID interno da instância. Ex.: linha_1")
    parser.add_argument("--name", "--nome", dest="instance_name", default=None, help="Nome exibido da linha. Ex.: Linha 1 - Esteira 1")
    parser.add_argument("--camera", dest="camera_index", type=int, default=None, help="Índice da câmera. Ex.: 0 ou 1")
    return parser.parse_args()


def main():
    args = parse_args()

    if args.line_number is not None:
        os.environ["TUBOVISION_LINE_NUMBER"] = str(args.line_number)
        os.environ.setdefault("TUBOVISION_INSTANCE_ID", f"linha_{args.line_number}")
        os.environ.setdefault("TUBOVISION_INSTANCE_NAME", f"Linha {args.line_number} - Esteira {args.line_number}")

    if args.instance_id:
        os.environ["TUBOVISION_INSTANCE_ID"] = args.instance_id

    if args.instance_name:
        os.environ["TUBOVISION_INSTANCE_NAME"] = args.instance_name

    if args.camera_index is not None:
        os.environ["TUBOVISION_CAMERA_INDEX"] = str(args.camera_index)

    from ui.app import main as ui_main
    ui_main()


if __name__ == "__main__":
    main()
