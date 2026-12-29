import 'core/api_client.dart';
import 'core/auth_store.dart';

export 'core/event_reminders.dart'
    show EventReminder, EventsReminders, KeptEvent;
export 'core/exceptions.dart'
    show ApiException, ConflictException, NetworkException, NotFoundException;
export 'core/host_session.dart' show EventsHostSession;
export 'core/telegram_account.dart' show TelegramAccount, TelegramState;
export 'features/add_to_group/add_to_group_screen.dart'
    show EventsAddToGroupScreen, OpenExternal;

Future<Uri> requestEventsTelegramLink() async {
  _requireHost();
  return requestTelegramLink();
}

Future<bool> eventsTelegramLinked() async {
  _requireHost();
  final profile = await bootstrapSession();
  return profile.telegramLinked;
}

void _requireHost() {
  if (AuthStore.host == null) throw StateError('events is not started');
}
