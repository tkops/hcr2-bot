from __future__ import annotations

from hcr2.models.teamevent import TeamEvent, TeamEventVehicle
from hcr2.services.teamevents import DefaultWeek


def print_teamevent_list(events: list[TeamEvent]) -> None:
    print(f"{'ID.':>4} {'Year':<6} {'Wk':<4}  {'Name'}")
    print("-" * 40)
    for event in events:
        print(f"{event.id:>3}. {event.iso_year:<6} {event.iso_week:<4}  {event.name}")


def print_teamevent_summary_list(events: list[TeamEvent]) -> None:
    print(f"{'ID.':>4} {'Year':<6} {'Wk':<4}  {'Name':<25}  {'Tracks':<6}  {'Score/Track':<12}")
    print("-" * 70)
    for event in events:
        print(
            f"{event.id:>3}. {event.iso_year:<6} {event.iso_week:<4}  "
            f"{event.name:<25}  {event.tracks:<6}  {event.max_score_per_track:<12}"
        )


def print_teamevent_detail(event: TeamEvent, vehicles: list[TeamEventVehicle]) -> None:
    print(f"\nTeam event {event.id}:")
    print(f"  Name         : {event.name}")
    print(f"  Year/Wk      : {event.iso_year}/W{event.iso_week}")
    print(f"  Tracks       : {event.tracks}")
    print(f"  Score/Track  : {event.max_score_per_track}")
    print(f"  Vehicles     :")
    if vehicles:
        for vehicle in vehicles:
            print(f"    - {vehicle.id}: {vehicle.name}")
    else:
        print("    (none)")



def print_default_week_not_current(name: str, week: DefaultWeek) -> None:
    next_week = f"{week.iso_year}/W{week.iso_week:02d}"
    print(
        f"❌ Next free week is {next_week}, but today is in "
        f"{week.current_year}/W{week.current_week:02d}. Nothing was added."
    )
    print(f'   Pass the week explicitly: teamevent add --name "{name}" --week {next_week}')
    print(f"   In Discord: .t+ {name} {week.iso_year}/{week.iso_week}")
