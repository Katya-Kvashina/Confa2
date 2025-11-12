import toml
import sys
from pathlib import Path


def load_config(config_path):
    with open(config_path, 'r', encoding='utf-8') as file:
        return toml.load(file)


def validate_config(config):
    errors = []
    required_keys = [
        'package_name',
        'repository_url',
        'test_repo_mode',
        'output_image',
        'max_depth',
        'filter_substring'
    ]

    for key in required_keys:
        if key not in config:
            errors.append(f"Missing required parameter: {key}")

    if 'package_name' in config:
        if not isinstance(config['package_name'], str) or not config['package_name'].strip():
            errors.append("package_name must be a non-empty string")

    if 'repository_url' in config:
        if not isinstance(config['repository_url'], str) or not config['repository_url'].strip():
            errors.append("repository_url must be a non-empty string")

    if 'test_repo_mode' in config:
        if not isinstance(config['test_repo_mode'], bool):
            errors.append("test_repo_mode must be a boolean")

    if 'output_image' in config:
        if not isinstance(config['output_image'], str) or not config['output_image'].strip():
            errors.append("output_image must be a non-empty string")

    if 'max_depth' in config:
        if not isinstance(config['max_depth'], int) or config['max_depth'] < 0:
            errors.append("max_depth must be a non-negative integer")

    if 'filter_substring' in config:
        if not isinstance(config['filter_substring'], str):
            errors.append("filter_substring must be a string")

    if errors:
        raise ValueError("Configuration errors:\n" + "\n".join(errors))


def main():
    config_path = Path("config.toml")

    if not config_path.exists():
        print(f"Configuration file {config_path} not found", file=sys.stderr)
        sys.exit(1)

    try:
        config = load_config(config_path)
        validate_config(config)

        for key, value in config.items():
            print(f"{key} = {value}")
    except ValueError as e:
        print(e, file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print(f"Error loading configuration: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()