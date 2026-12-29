part of 'app.dart';

class _SampleEventsFeature extends EventsFeature {
  _SampleEventsFeature({super.key, required List<Map<String, dynamic>> events})
    : events = List.unmodifiable(events.map(_sampleEvent)),
      super.standalone();

  final List<EventModel> events;

  static EventModel _sampleEvent(Map<String, dynamic> json) {
    final cover = json['cover_url'] as String?;
    return EventModel.fromJson({
      ...json,
      'status': 'approved',
      'cover_url': cover != null && cover.startsWith('asset:') ? cover : null,
    });
  }

  @override
  State<_SampleEventsFeature> createState() => _SampleEventsFeatureState();
}

class _SampleEventsFeatureState extends State<_SampleEventsFeature> {
  @override
  Widget build(BuildContext context) =>
      EventsStringsScope(child: EventsHomeScreen(sampleEvents: widget.events));
}
