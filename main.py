import toml
import sys
import argparse
from pathlib import Path
import json
import subprocess
import requests
import tempfile
import zipfile
from xml.etree import ElementTree as ET
from urllib.parse import urljoin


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


def get_package_dependencies_real_nuget(package_name, repository_url, package_version):
    """
    Извлекает зависимости из .nuspec файла пакета .NET (NuGet).
    repository_url должен быть URL к NuGet API (например, https://api.nuget.org/v3-flatcontainer/)
    """
    # Попробуем получить .nuspec по API
    # URL: https://api.nuget.org/v3-flatcontainer/{package_name-lower}/{version}/{package_name-lower}.nuspec
    package_name_lower = package_name.lower()
    nuspec_url = f"{repository_url.rstrip('/')}/{package_name_lower}/{package_version}/{package_name_lower}.nuspec"

    response = requests.get(nuspec_url)
    if response.status_code == 200:
        nuspec_content = response.text
    else:
        # Попробуем скачать .nupkg и извлечь .nuspec
        nupkg_url = f"{repository_url.rstrip('/')}/{package_name_lower}/{package_version}/{package_name_lower}.{package_version}.nupkg"
        response = requests.get(nupkg_url)
        if response.status_code != 200:
            # --- ИСПРАВЛЕНО: Возвращаем пустой список, если .nuspec/.nupkg не найден ---
            print(f"[WARNING] Could not download .nuspec or .nupkg for {package_name} version {package_version} from {repository_url}. Skipping dependencies for this package.", file=sys.stderr)
            return []
            # raise ValueError(f"Could not download .nuspec or .nupkg for {package_name} version {package_version} from {repository_url}")

        # Создаём временный файл .nupkg
        with tempfile.NamedTemporaryFile(delete=False, suffix=".nupkg") as temp_nupkg:
            temp_nupkg.write(response.content)
            temp_nupkg_path = temp_nupkg.name

        try:
            # .nupkg - это zip-архив
            with zipfile.ZipFile(temp_nupkg_path, 'r') as zip_ref:
                # Ищем файл .nuspec внутри
                nuspec_filename = None
                for name in zip_ref.namelist():
                    if name.lower().endswith('.nuspec'):
                        nuspec_filename = name
                        break

                if not nuspec_filename:
                    print(f"[WARNING] .nuspec file not found inside .nupkg for {package_name}. Skipping dependencies for this package.", file=sys.stderr)
                    return []

                with zip_ref.open(nuspec_filename) as nuspec_file:
                    nuspec_content = nuspec_file.read().decode('utf-8')

        finally:
            import os
            os.unlink(temp_nupkg_path)

    # Парсим .nuspec
    try:
        root = ET.fromstring(nuspec_content)
    except ET.ParseError as e:
        print(f"[ERROR] Could not parse .nuspec file for {package_name}: {e}. Skipping dependencies for this package.", file=sys.stderr)
        return []

    # Пространства имён в .nuspec
    namespaces = {
        'ns': 'http://schemas.microsoft.com/packaging/2013/05/nuspec.xsd',
        'legacy': 'http://schemas.microsoft.com/packaging/2010/07/nuspec.xsd'
    }

    # Ищем зависимости в <metadata><dependencies>
    # --- ИСПРАВЛЕНО: Явная проверка на None ---
    metadata = root.find('.//ns:metadata', namespaces) or root.find('.//legacy:metadata', namespaces)
    if metadata is None:
        print(f"[WARNING] <metadata> not found in .nuspec for {package_name}. Skipping dependencies for this package.", file=sys.stderr)
        return []

    dependencies = metadata.find('.//ns:dependencies', namespaces) or metadata.find('.//legacy:dependencies', namespaces)
    if dependencies is None:
        return []

    deps_list = []
    # Ищем <dependency id="..." version="..." />
    # --- ИСПРАВЛЕНО: Явная проверка на None для найденных элементов ---
    for dep in dependencies.findall('.//ns:dependency', namespaces):
        id_elem = dep.get('id')
        if id_elem:
            deps_list.append(id_elem)
    for dep in dependencies.findall('.//legacy:dependency', namespaces):
        id_elem = dep.get('id')
        if id_elem:
            deps_list.append(id_elem)

    # Убираем дубликаты
    deps_list = list(set(deps_list))
    return deps_list


def build_dependency_graph(start_package, config):
    max_depth = config['max_depth']
    filter_substring = config.get('filter_substring', "")
    test_mode = config.get('test_repo_mode', False)

    if test_mode:
        graph_data = load_test_graph(config['test_repo_path'])
        dependencies_func = lambda pkg: get_dependencies_from_test_graph(graph_data, pkg)
    else:
        repo_url = config['repository_url']
        package_version = config.get('package_version', '1.0.0') # Используем .get для безопасности
        dependencies_func = lambda pkg: get_package_dependencies_real_nuget(pkg, repo_url, config['package_version'])


    graph = {}
    visited = set()
    stack = [(start_package, 0)] # DFS без рекурсии

    while stack:
        current, depth = stack.pop() # Это делает его DFS

        if depth > max_depth:
            continue

        if current in visited:
            continue

        visited.add(current)

        deps = dependencies_func(current)

        if filter_substring:
            deps = [d for d in deps if filter_substring.lower() not in d.lower()]

        graph[current] = deps

        for dep in deps:
            if dep not in visited and depth + 1 <= max_depth:
                stack.append((dep, depth + 1))

    return graph


def topological_sort(graph):
    in_degree = {}
    all_nodes = set()
    for pkg, deps in graph.items():
        all_nodes.add(pkg)
        for dep in deps:
            all_nodes.add(dep)

    for node in all_nodes:
        in_degree[node] = 0

    for pkg, deps in graph.items():
        for dep in deps:
            in_degree[dep] += 1

    queue = [node for node in all_nodes if in_degree[node] == 0]
    result = []

    while queue:
        current = queue.pop(0)
        result.append(current)

        # Уменьшаем степени зависимых
        for pkg, deps in graph.items():
            if current in deps:
                in_degree[current] -= 1
                if in_degree[current] == 0:
                    queue.append(current)

    return result


def graph_to_d2(graph):
    lines = []
    for pkg, deps in graph.items():
        for dep in deps:
            lines.append(f'  "{pkg}" -> "{dep}"')
    return "graph {\n" + "\n".join(lines) + "\n}"


def save_svg_from_d2(d2_content, output_path):
    d2_file = "temp.d2"
    with open(d2_file, "w", encoding="utf-8") as f:
        f.write(d2_content)

    print(f"[DEBUG] Calling: d2 {d2_file} {output_path}")

    # Попробуем вызвать d2 напрямую
    result = subprocess.run(
        ["d2", d2_file, output_path],
        capture_output=True,
        text=True
    )

    print(f"[DEBUG] D2 return code: {result.returncode}")
    if result.stdout:
        print(f"[DEBUG] D2 stdout: {result.stdout}")
    if result.stderr:
        print(f"[DEBUG] D2 stderr: {result.stderr}")

    if result.returncode != 0:
        raise RuntimeError(f"D2 failed with return code {result.returncode}")
    else:
        print(f"SVG successfully saved to {output_path}")


def main():
    parser = argparse.ArgumentParser(description="Dependency Graph Visualizer")
    parser.add_argument(
        "config",
        nargs="?",
        default="config.toml",
        help="Path to the config file (default: config.toml)"
    )
    parser.add_argument(
        "--show-load-order",
        action="store_true",
        help="Show the load order of dependencies (topological sort)"
    )
    parser.add_argument(
        "--visualize",
        action="store_true",
        help="Generate D2 diagram and save as SVG"
    )
    args = parser.parse_args()

    config_path = Path(args.config)

    if not config_path.exists():
        print(f"Configuration file {config_path} not found", file=sys.stderr)
        sys.exit(1)

    try:
        config = load_config(config_path)
        validate_config(config)

        # Проверим, есть ли package_version в config, если нет, добавим или выведем ошибку
        if 'package_version' not in config:
            config['package_version'] = '1.0.0' # Или вызвать ошибку
            # raise ValueError("package_version is required in config.toml for real repo mode")

        print("Configuration loaded:")
        for key, value in config.items():
            print(f"  {key}: {value}")

        start_package = config['package_name']

        graph = build_dependency_graph(start_package, config)

        if args.show_load_order:
            print("\nDependency graph built (for load order):")
            print("{")
            items = list(graph.items())
            for i, (pkg, deps) in enumerate(items):
                comma = "," if i < len(items) - 1 else ""
                print(f'  "{pkg}": {deps}{comma}')
            print("}")

            load_order = topological_sort(graph)
            print("\nLoad order (topological sort):")
            print(load_order)
        elif args.visualize:
            print("[DEBUG] Visualize mode is ON")
            d2_content = graph_to_d2(graph)
            print("\nD2 representation:")
            print(d2_content)

            output_image = config['output_image']
            save_svg_from_d2(d2_content, output_path=output_image)
        else:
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