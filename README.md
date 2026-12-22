# EventHub

A backend API for a simple event ticketing platform. People can browse events, reserve seats and cancel reservations. Built with Django and Django REST Framework for the AirTribe Backend Python track (Module 8 core project).

## How to run the project

Needs Python 3.12 or later (the repo pins 3.12.12 in `.python-version` for pyenv).

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

The API is then at http://127.0.0.1:8000/api/. `migrate` creates a local `db.sqlite3`, which is not committed.

Run the tests:

```bash
python manage.py test events
```

13 tests cover every item on the brief's testing checklist (creating and filtering events, reserving, overbooking, cancelling, filtering reservations and the request log) plus the edge cases around editing and deleting.

## Endpoints

All requests and responses are JSON. Validation errors come back as `400 Bad Request` with the field name, or `non_field_errors`, as the key.

### Events

| Method | URL | What it does |
|---|---|---|
| GET | `/api/events/` | Lists all events, soonest first. Each event shows `reservations_count`, the number of confirmed reservations. |
| GET | `/api/events/?status=upcoming` | Lists events with that status (`upcoming`, `ongoing`, `completed` or `cancelled`). |
| GET | `/api/events/?venue=bangalore` | Lists events whose venue contains the text, ignoring case. Both filters can be used together. |
| POST | `/api/events/` | Creates an event. `available_seats` cannot be more than `total_seats`. |
| GET | `/api/events/{id}/` | Shows one event. |
| PUT / PATCH | `/api/events/{id}/` | Updates an event. The seat check also applies to a PATCH that sends only one of the two seat fields, and `available_seats` plus the seats already reserved cannot exceed `total_seats`. |
| DELETE | `/api/events/{id}/` | Deletes an event and its reservations. |

### Reservations

| Method | URL | What it does |
|---|---|---|
| GET | `/api/reservations/` | Lists all reservations, newest first. |
| GET | `/api/reservations/?event_id=1` | Lists the reservations for one event. |
| POST | `/api/reservations/` | Reserves seats and takes them off the event's `available_seats`. Returns `201 Created`. Fails with `400` if fewer than 1 seat is asked for, the event is completed or cancelled, or there are not enough seats left. |
| GET | `/api/reservations/{id}/` | Shows one reservation. |
| PUT / PATCH | `/api/reservations/{id}/` | Updates the attendee's name or email. The event and seat count cannot be changed this way; cancel and book again instead. |
| DELETE | `/api/reservations/{id}/` | Deletes a reservation. If it was still confirmed, its seats go back to the event. Returns `204 No Content`. |
| POST | `/api/reservations/{id}/cancel/` | Cancels a reservation and gives its seats back to the event. No body needed. Cancelling twice returns `400` with `{"error": "Already cancelled."}`. |

### Example

Reserve seats, `POST /api/reservations/`:

```json
{
  "event": 1,
  "attendee_name": "Priya Sharma",
  "attendee_email": "priya@example.com",
  "seats_reserved": 2
}
```

If the event has only 1 seat left, the answer is `400`:

```json
{"non_field_errors": ["Only 1 seat(s) available."]}
```

## Request logging

`events/middleware.py` has a `RequestLoggingMiddleware` that times every request and logs one line to the terminal, for example:

```
POST /api/reservations/ - 201 - 0.05s
```

## Design decision: locking the event row when seats change

The brief deducts seats inside the serializer's `create()` and leaves race conditions for later. I went one step further, because two people booking the last seat at the same time is the main risk in a ticketing system.

`create()` runs inside `transaction.atomic()` and reads the event again with `select_for_update()`. That locks the event row until the reservation is saved, so a second request for the same event waits, then sees the updated seat count and gets a `400` instead of overbooking. The seat check runs again under the lock, because the first check in `validate()` happened before the lock was taken. `cancel` works the same way, so a double click cannot give the seats back twice.

The trade-off: requests for the same event queue up for a moment. Requests for different events do not block each other. SQLite locks the whole database on writes, so the row lock matters most on PostgreSQL or MySQL, but the code is the same either way.

For the same reason, editing a reservation cannot change its event or seat count. Seats only move through create, cancel and delete, so `available_seats` always matches the confirmed reservations.

## Postman

`docs/EventHub.postman_collection.json` has the requests in order: create an event, reserve, overbook, cancel and the filters. Run them top to bottom on a fresh database. Screenshots of the three required responses are in `docs/`.

**Reserve 2 seats (201)**

![Reserve 201](docs/reserve-201.jpg)

**Overbook (400)**

![Overbook 400](docs/overbook-400.jpg)

**Cancel (200)**

![Cancel 200](docs/cancel-200.jpg)

## Project structure

```
eventhub/
├── manage.py
├── eventhub/          settings.py, urls.py
├── events/
│   ├── models.py      Event, Reservation
│   ├── serializers.py
│   ├── views.py       EventViewSet, ReservationViewSet (with the cancel action)
│   ├── urls.py        DefaultRouter
│   ├── middleware.py  RequestLoggingMiddleware
│   ├── tests.py
│   └── migrations/
├── docs/              Postman collection and screenshots
└── requirements.txt
```
