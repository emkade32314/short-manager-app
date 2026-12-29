#!/bin/bash
# Buduje bin/helper z helper/main.swift
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p bin
swiftc -O -target arm64-apple-macos13.0 -o bin/helper helper/main.swift
