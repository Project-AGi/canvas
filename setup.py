from setuptools import find_namespace_packages, setup


# The repository root packages v3, the current version. v1/ and v2/ are
# frozen snapshots; install one of those directories directly to run it.
setup(
    name="aiva-canvas",
    version="0.3.1",
    description="AIVA's vector drawing engine: action language, SVG renderer, stroke dynamics and palette harmonization",
    python_requires=">=3.10",
    package_dir={"": "v3/src"},
    packages=find_namespace_packages(where="v3/src"),
    extras_require={"test": ["pytest", "jsonschema"]},
    entry_points={"console_scripts": ["canvas = canvas.cli:main"]},
)
