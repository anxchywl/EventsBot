part of 'app.dart';

class EventsApp extends StatelessWidget {
  const EventsApp({
    super.key,
    this.onStandaloneSignIn,
    this.onDevelopmentRoleSwitch,
  });

  final Future<void> Function()? onStandaloneSignIn;
  final Future<void> Function()? onDevelopmentRoleSwitch;

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      theme: NumerTheme.build(
        seed: Colors.indigo,
        brightness: Brightness.light,
      ),
      darkTheme: NumerTheme.build(
        seed: Colors.indigo,
        brightness: Brightness.dark,
      ),
      debugShowCheckedModeBanner: false,
      localizationsDelegates: EventsStrings.localizationsDelegates,
      supportedLocales: EventsStrings.supportedLocales,
      home: EventsStringsScope(
        child: _StandaloneSessionGate(
          onStandaloneSignIn: onStandaloneSignIn,
          onDevelopmentRoleSwitch: onDevelopmentRoleSwitch,
        ),
      ),
    );
  }
}

class _StandaloneSessionGate extends StatefulWidget {
  const _StandaloneSessionGate({
    required this.onStandaloneSignIn,
    required this.onDevelopmentRoleSwitch,
  });

  final Future<void> Function()? onStandaloneSignIn;
  final Future<void> Function()? onDevelopmentRoleSwitch;

  @override
  State<_StandaloneSessionGate> createState() => _StandaloneSessionGateState();
}

class _StandaloneSessionGateState extends State<_StandaloneSessionGate> {
  bool _signingIn = false;
  String? _error;

  Future<void> _signIn() async {
    final signIn = widget.onStandaloneSignIn;
    if (signIn == null || _signingIn) return;
    setState(() {
      _signingIn = true;
      _error = null;
    });
    try {
      await signIn();
      if (!AuthStore.isLoggedIn) {
        throw StateError(EventsL10n.current.developmentSignInFailed);
      }
    } catch (error) {
      if (mounted) {
        setState(() => _error = error.toString());
      }
    } finally {
      if (mounted) setState(() => _signingIn = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return ValueListenableBuilder<int>(
      valueListenable: AuthStore.sessionChanges,
      builder: (context, _, _) {
        if (AuthStore.isLoggedIn) {
          return EventsFeature.standalone(
            onDevelopmentRoleSwitch: widget.onDevelopmentRoleSwitch,
          );
        }
        // debug builds can preview the shell before signing in
        if (kDebugMode) {
          return EventsHomeScreen(
            onDevelopmentRoleSwitch: widget.onDevelopmentRoleSwitch,
          );
        }
        return _SessionRequiredScreen(
          canUseDevelopmentAccess: widget.onStandaloneSignIn != null,
          isLoading: _signingIn,
          error: _error,
          onRetry: _signIn,
        );
      },
    );
  }
}

class _SessionRequiredScreen extends StatelessWidget {
  const _SessionRequiredScreen({
    required this.canUseDevelopmentAccess,
    required this.isLoading,
    required this.error,
    required this.onRetry,
  });

  final bool canUseDevelopmentAccess;
  final bool isLoading;
  final String? error;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    final message = canUseDevelopmentAccess
        ? EventsL10n.current.developmentAccountUnavailable
        : EventsL10n.current.authenticationRequired;
    return Scaffold(
      body: SafeArea(
        child: Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 420),
            child: Padding(
              padding: AppSpacing.screenPadding,
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Text(
                    EventsL10n.current.sessionRequiredTitle,
                    textAlign: TextAlign.center,
                    style: AppTextStyles.of(context).titleLarge,
                  ),
                  const SizedBox(height: AppSpacing.sm),
                  Text(
                    error ?? message,
                    textAlign: TextAlign.center,
                    style: AppTextStyles.of(context).bodyMedium.copyWith(
                      color: error == null
                          ? AppColors.of(context).textSecondary
                          : AppColors.of(context).error,
                    ),
                  ),
                  if (canUseDevelopmentAccess) ...[
                    const SizedBox(height: AppSpacing.lg),
                    AppPrimaryButton(
                      width: double.infinity,
                      loadingHint: EventsL10n.current.loading,
                      size: AppButtonSize.medium,
                      text: EventsL10n.current.retryDevelopmentSignIn,
                      isLoading: isLoading,
                      onPressed: isLoading ? null : onRetry,
                    ),
                  ],
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}
