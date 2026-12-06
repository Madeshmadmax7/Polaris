.DEFAULT_GOAL := help

ifeq ($(OS),Windows_NT)
  PY := python
else
  PY := python3
endif

.PHONY: help setup setup.api setup.ui setup.mob setup.desk \
        dev dev.all api.dev ui.dev web.dev frontend.dev mob.dev mobile.dev desk.dev desktop.dev \
        api ui web mob desk ext doctor kill stop menu

help:
	@$(PY) polaris.py help

setup:
	@$(PY) polaris.py setup

setup.api:
	@$(PY) polaris.py setup.api

setup.ui:
	@$(PY) polaris.py setup.ui

setup.mob:
	@$(PY) polaris.py setup.mob

setup.desk:
	@$(PY) polaris.py setup.desk

dev:
	@$(PY) polaris.py dev

dev.all:
	@$(PY) polaris.py dev.all

api.dev api:
	@$(PY) polaris.py api.dev

ui.dev web.dev frontend.dev ui web:
	@$(PY) polaris.py ui.dev

mob.dev mobile.dev mob:
	@$(PY) polaris.py mob.dev

desk.dev desktop.dev desk:
	@$(PY) polaris.py desk.dev

ext:
	@$(PY) polaris.py ext

doctor:
	@$(PY) polaris.py doctor

kill stop:
	@$(PY) polaris.py kill

menu:
	@$(PY) polaris.py menu
