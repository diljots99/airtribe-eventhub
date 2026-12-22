from django.test import TestCase
from rest_framework.test import APIClient

from .models import Event, Reservation


class EventHubTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.event = Event.objects.create(
            title='PyCon India', venue='NIMHANS Convention Centre, Bangalore',
            date='2026-09-20', total_seats=3, available_seats=3,
        )

    def reserve(self, seats, event=None):
        return self.client.post('/api/reservations/', {
            'event': (event or self.event).id, 'attendee_name': 'Priya Sharma',
            'attendee_email': 'priya@example.com', 'seats_reserved': seats,
        }, format='json')

    def test_create_and_list_events(self):
        r = self.client.post('/api/events/', {
            'title': 'DjangoCon', 'venue': 'Online', 'date': '2026-10-01',
            'total_seats': 50, 'available_seats': 50,
        }, format='json')
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.data['reservations_count'], 0)
        self.assertEqual(len(self.client.get('/api/events/').data), 2)

    def test_available_cannot_exceed_total(self):
        r = self.client.post('/api/events/', {
            'title': 'X', 'venue': 'Y', 'date': '2026-10-01',
            'total_seats': 5, 'available_seats': 6,
        }, format='json')
        self.assertEqual(r.status_code, 400)
        # A PATCH with only available_seats is checked against the saved total.
        r = self.client.patch(f'/api/events/{self.event.id}/', {'available_seats': 10}, format='json')
        self.assertEqual(r.status_code, 400)

    def test_filter_events_by_status_and_venue(self):
        Event.objects.create(title='Old', venue='Delhi', date='2026-01-01',
                             total_seats=1, available_seats=1, status='completed')
        self.assertEqual(len(self.client.get('/api/events/?status=completed').data), 1)
        self.assertEqual(len(self.client.get('/api/events/?venue=bangalore').data), 1)

    def test_reservation_deducts_seats(self):
        r = self.reserve(2)
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.data['status'], 'confirmed')
        self.event.refresh_from_db()
        self.assertEqual(self.event.available_seats, 1)
        self.assertEqual(self.client.get(f'/api/events/{self.event.id}/').data['reservations_count'], 1)

    def test_overbooking_returns_400(self):
        self.reserve(2)
        r = self.reserve(2)
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.data['non_field_errors'], ['Only 1 seat(s) available.'])
        self.event.refresh_from_db()
        self.assertEqual(self.event.available_seats, 1)

    def test_zero_seats_and_closed_event_rejected(self):
        self.assertEqual(self.reserve(0).status_code, 400)
        self.event.status = 'cancelled'
        self.event.save()
        r = self.reserve(1)
        self.assertEqual(r.status_code, 400)
        self.assertIn('cancelled', str(r.data))

    def test_cancel_restores_seats_once(self):
        rid = self.reserve(2).data['id']
        r = self.client.post(f'/api/reservations/{rid}/cancel/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data['status'], 'cancelled')
        self.event.refresh_from_db()
        self.assertEqual(self.event.available_seats, 3)
        r = self.client.post(f'/api/reservations/{rid}/cancel/')
        self.assertEqual(r.status_code, 400)
        self.event.refresh_from_db()
        self.assertEqual(self.event.available_seats, 3)

    def test_update_cannot_change_seats(self):
        rid = self.reserve(1).data['id']
        r = self.client.patch(f'/api/reservations/{rid}/', {'seats_reserved': 3}, format='json')
        self.assertEqual(r.status_code, 400)
        r = self.client.patch(f'/api/reservations/{rid}/', {'attendee_name': 'Priya S'}, format='json')
        self.assertEqual(r.status_code, 200)

    def test_filter_reservations_by_event(self):
        other = Event.objects.create(title='B', venue='Pune', date='2026-11-01',
                                     total_seats=5, available_seats=5)
        self.reserve(1)
        self.reserve(1, other)
        r = self.client.get(f'/api/reservations/?event_id={other.id}')
        self.assertEqual([x['event'] for x in r.data], [other.id])

    def test_middleware_logs_each_request(self):
        with self.assertLogs('events.middleware', level='INFO') as logs:
            self.client.get('/api/events/')
        self.assertRegex(logs.output[0], r'GET /api/events/ - 200 - \d+\.\d{2}s')

    def test_delete_confirmed_reservation_restores_seats(self):
        rid = self.reserve(2).data['id']
        self.assertEqual(self.client.delete(f'/api/reservations/{rid}/').status_code, 204)
        self.event.refresh_from_db()
        self.assertEqual(self.event.available_seats, 3)
        # A cancelled reservation already gave its seats back.
        rid = self.reserve(1).data['id']
        self.client.post(f'/api/reservations/{rid}/cancel/')
        self.client.delete(f'/api/reservations/{rid}/')
        self.event.refresh_from_db()
        self.assertEqual(self.event.available_seats, 3)

    def test_bad_event_id_filter_returns_400(self):
        self.assertEqual(self.client.get('/api/reservations/?event_id=abc').status_code, 400)

    def test_event_edit_cannot_free_booked_seats(self):
        self.reserve(2)
        url = f'/api/events/{self.event.id}/'
        self.assertEqual(self.client.patch(url, {'available_seats': 3}, format='json').status_code, 400)
        self.assertEqual(self.client.patch(url, {'total_seats': 2}, format='json').status_code, 400)
        # Adding seats to the event is fine.
        r = self.client.patch(url, {'total_seats': 5, 'available_seats': 3}, format='json')
        self.assertEqual(r.status_code, 200)
