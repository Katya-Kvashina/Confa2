import toml
import sys
import argparse
from pathlib import Path
# from xml.etree import ElementTree as ET  # Пока не используется
import json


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

    if config.get('test_repo_mode'):
        if 'test_repo_path' not in config:
            errors.append("test_repo_path is required when test_repo_mode is true")

    if errors:
        raise ValueError("Configuration errors:\n" + "\n".join(errors))


def load_test_graph(path):
    """
    Загружает граф из тестового файла.
    Формат:
    A -> B
    A -> C
    B -> D
    """
    graph = {}
    with open(path, 'r', encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if '->' in line:
                src, dest = line.split('->')
                src = src.strip()
                dest = dest.strip()
                if src not in graph:
                    graph[src] = []
                graph[src].append(dest)
    return graph


def get_dependencies_from_test_graph(graph, package_name):
    return graph.get(package_name, [])


def get_package_dependencies_real(package_name, repository_url):
    # Заглушка: возвращает зависимости с версиями
    # В реальном приложении тут будет парсинг .nuspec
    deps_map = {
        'example-package': [
            {"name": "Newtonsoft.Json", "version": "13.0.1"},
            {"name": "Microsoft.Extensions.DependencyInjection", "version": "6.0.0"},
        ],
        'Newtonsoft.Json': [],
        'Microsoft.Extensions.DependencyInjection': [
            {"name": "Microsoft.Extensions.Primitives", "version": "6.0.0"}
        ],
        'Microsoft.Extensions.Primitives': []
    }
    result = deps_map.get(package_name, [])
    return [{"name": dep["name"], "version": dep["version"]} for dep in result]


def build_dependency_graph(start_package, config):
    max_depth = config['max_depth']
    filter_substring = config.get('filter_substring', "")
    test_mode = config.get('test_repo_mode', False)

    if test_mode:
        graph_data = load_test_graph(config['test_repo_path'])
        dependencies_func = lambda pkg: get_dependencies_from_test_graph(graph_data, pkg)
    else:
        repo_url = config['repository_url']
        dependencies_func = lambda pkg: [
            d['name'] for d in get_package_dependencies_real(pkg, repo_url)
        ]

    graph = {}
    visited = set()
    stack = [(start_package, 0)]

    while stack:
        current, depth = stack.pop()

        if depth > max_depth:
            continue

        if current in visited:
            continue

        visited.add(current)

        # Получаем зависимости
        deps = dependencies_func(current)

        # Фильтруем по подстроке
        if filter_substring:
            deps = [d for d in deps if filter_substring.lower() not in d.lower()]

        # Добавляем в граф
        graph[current] = deps

        # Добавляем в стек только те зависимости, которые ещё не посещены
        for dep in deps:
            if dep not in visited and depth + 1 <= max_depth:
                stack.append((dep, depth + 1))

    return graph


def main():
    parser = argparse.ArgumentParser(description="Dependency Graph Visualizer")
    parser.add_argument(
        "config",
        nargs="?",
        default="config.toml",
        help="Path to the config file (default: config.toml)"
    )
    args = parser.parse_args()

    config_path = Path(args.config)

    if not config_path.exists():
        print(f"Configuration file {config_path} not found", file=sys.stderr)
        sys.exit(1)

    try:
        config = load_config(config_path)
        validate_config(config)

        print("Configuration loaded:")
        for key, value in config.items():
            print(f"  {key}: {value}")

        start_package = config['package_name']

        graph = build_dependency_graph(start_package, config)

        print("\nDependency graph built:")
        print("{")
        items = list(graph.items())
        for i, (pkg, deps) in enumerate(items):
            comma = "," if i < len(items) - 1 else ""
            print(f'  "{pkg}": {deps}{comma}')
        print("}")

    except ValueError as e:
        print(e, file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()