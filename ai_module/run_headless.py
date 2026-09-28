from pathlib import Path
from vision.config import load_config
from vision.model_registry import ModelRegistry
from vision.inspection import Inspector


def main():
    cfg = load_config()
    registry = ModelRegistry(cfg)
    inspector = Inspector(cfg, registry)

    model_name = cfg.app.default_model
    if not model_name:
        print("Defina app.default_model no configs/default.yaml")
        return

    if not registry.model_exists(model_name):
        print(f"Modelo '{model_name}' não existe.")
        return

    result = inspector.inspect_once(model_name)
    print(result.to_dict())


if __name__ == "__main__":
    main()
