from django.db import transaction
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from .models import Event, Reservation
from .serializers import EventSerializer, ReservationSerializer


def release_seats(reservation):
    # Call inside transaction.atomic(): locks the event row while adding the seats back.
    event = Event.objects.select_for_update().get(pk=reservation.event_id)
    event.available_seats += reservation.seats_reserved
    event.save(update_fields=['available_seats'])


class EventViewSet(viewsets.ModelViewSet):
    serializer_class = EventSerializer

    def get_queryset(self):
        queryset = Event.objects.all()
        status_param = self.request.query_params.get('status')
        venue_param = self.request.query_params.get('venue')
        if status_param:
            queryset = queryset.filter(status=status_param)
        if venue_param:
            queryset = queryset.filter(venue__icontains=venue_param)
        return queryset


class ReservationViewSet(viewsets.ModelViewSet):
    serializer_class = ReservationSerializer

    def get_queryset(self):
        queryset = Reservation.objects.select_related('event')
        event_id = self.request.query_params.get('event_id')
        if event_id:
            if not event_id.isdigit():
                raise ValidationError({'event_id': 'Must be a number.'})
            queryset = queryset.filter(event_id=event_id)
        return queryset

    def perform_destroy(self, instance):
        # Deleting a confirmed reservation gives its seats back, like cancel does.
        with transaction.atomic():
            reservation = Reservation.objects.select_for_update().get(pk=instance.pk)
            if reservation.status == 'confirmed':
                release_seats(reservation)
            reservation.delete()

    # detail=True gives the URL /reservations/{id}/cancel/
    @action(detail=True, methods=['post'])
    def cancel(self, request, pk=None):
        with transaction.atomic():
            reservation = self.get_object()
            # Lock both rows so a double click cannot give the seats back twice.
            reservation = Reservation.objects.select_for_update().get(pk=reservation.pk)
            if reservation.status == 'cancelled':
                return Response({'error': 'Already cancelled.'}, status=400)
            release_seats(reservation)
            reservation.status = 'cancelled'
            reservation.save(update_fields=['status'])
        return Response(self.get_serializer(reservation).data)
