from django.db import transaction
from django.db.models import Sum
from rest_framework import serializers

from .models import Event, Reservation


class EventSerializer(serializers.ModelSerializer):
    reservations_count = serializers.SerializerMethodField()

    class Meta:
        model = Event
        fields = ['id', 'title', 'venue', 'date', 'total_seats',
                  'available_seats', 'status', 'created_at', 'reservations_count']

    def get_reservations_count(self, obj):
        return obj.reservations.filter(status='confirmed').count()

    def validate(self, data):
        # On a PATCH only some fields arrive, so fall back to the saved values.
        total = data.get('total_seats', getattr(self.instance, 'total_seats', 0))
        available = data.get('available_seats', getattr(self.instance, 'available_seats', 0))
        if available > total:
            raise serializers.ValidationError('available_seats cannot exceed total_seats.')
        if self.instance is not None:
            # Seats held by confirmed reservations cannot be handed out again.
            booked = self.instance.reservations.filter(status='confirmed').aggregate(
                n=Sum('seats_reserved'))['n'] or 0
            if available + booked > total:
                raise serializers.ValidationError(
                    f'available_seats plus the {booked} seat(s) already reserved '
                    f'cannot exceed total_seats.'
                )
        return data


class ReservationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Reservation
        fields = ['id', 'event', 'attendee_name', 'attendee_email',
                  'seats_reserved', 'status', 'created_at']
        read_only_fields = ['status', 'created_at']

    def validate_seats_reserved(self, value):
        if value < 1:
            raise serializers.ValidationError('Must reserve at least 1 seat.')
        return value

    def validate(self, data):
        if self.instance is not None:
            # Seats only change through create and cancel, so an edit cannot move them.
            if 'event' in data and data['event'] != self.instance.event:
                raise serializers.ValidationError('A reservation cannot be moved to another event.')
            if 'seats_reserved' in data and data['seats_reserved'] != self.instance.seats_reserved:
                raise serializers.ValidationError('Cancel and book again to change the seat count.')
            return data

        event = data.get('event')
        if event.status not in ('upcoming', 'ongoing'):
            raise serializers.ValidationError(
                f'Cannot reserve seats for a {event.status} event.'
            )
        if data.get('seats_reserved', 0) > event.available_seats:
            raise serializers.ValidationError(
                f'Only {event.available_seats} seat(s) available.'
            )
        return data

    def create(self, validated_data):
        with transaction.atomic():
            # Lock the event row and check again, so two requests for the last
            # seat cannot both pass the check made in validate().
            event = Event.objects.select_for_update().get(pk=validated_data['event'].pk)
            seats = validated_data['seats_reserved']
            if seats > event.available_seats:
                raise serializers.ValidationError(
                    {'non_field_errors': [f'Only {event.available_seats} seat(s) available.']}
                )
            event.available_seats -= seats
            event.save(update_fields=['available_seats'])
            validated_data['event'] = event
            return Reservation.objects.create(**validated_data)
