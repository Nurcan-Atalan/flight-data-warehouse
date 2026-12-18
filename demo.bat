@echo off
rem Loads the five sample flights into flights.db and shows two reports.
python -m fdw import-all data --db flights.db
python -m fdw list --db flights.db
python -m fdw query q02_link_quality --db flights.db
