from setuptools import setup, find_packages

setup(
    name="agent-watchdog",
    version="0.1.0",
    description="Agentic Government Oversight: Open-source toolkit for automated public accountability",
    long_description=open("README.md").read(),
    long_description_content_type="text/markdown",
    author="Agent Watchdog Contributors",
    url="https://github.com/rayhe/agent-watchdog",
    packages=find_packages(),
    python_requires=">=3.10",
    install_requires=[
        "pyyaml>=6.0",
        "pdfplumber>=0.10.0",
        "requests>=2.31.0",
        "beautifulsoup4>=4.12.0",
        "lxml>=5.0.0",
    ],
    classifiers=[
        "Development Status :: 3 - Alpha",
        "Intended Audience :: Developers",
        "License :: OSI Approved :: MIT License",
        "Programming Language :: Python :: 3",
        "Programming Language :: Python :: 3.10",
        "Programming Language :: Python :: 3.11",
        "Programming Language :: Python :: 3.12",
        "Topic :: Software Development :: Libraries",
    ],
)
