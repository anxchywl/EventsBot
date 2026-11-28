part of 'event_detail_screen.dart';

const String _commentFieldId = 'comment';

class _ModerationCommentSheet extends StatefulWidget {
  const _ModerationCommentSheet({
    required this.icon,
    required this.iconColor,
    required this.title,
    required this.description,
    required this.actionText,
    required this.isDestructive,
    required this.commentRequired,
  });

  final AppIconData icon;
  final Color iconColor;
  final String title;
  final String description;
  final String actionText;
  final bool isDestructive;
  final bool commentRequired;

  @override
  State<_ModerationCommentSheet> createState() =>
      _ModerationCommentSheetState();
}

class _ModerationCommentSheetState extends State<_ModerationCommentSheet> {
  final _controller = TextEditingController();
  late final NumerSheetFocusMode _focus;
  bool _showComment = false;

  @override
  void initState() {
    super.initState();
    _focus = NumerSheetFocusMode();
  }

  @override
  void dispose() {
    _controller.dispose();
    _focus.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final actionColor = widget.isDestructive
        ? AppColors.of(context).error
        : widget.iconColor;
    return NumerSheetBody(
      title: _showComment ? EventsL10n.current.comment : widget.title,
      focusMode: _focus,
      primaryAction: _SheetActionRow(
        cancelColor: AppColors.of(context).textSecondary,
        cancelBackground: AppColors.of(context).fieldBackground,
        actionColor: actionColor,
        actionText: _showComment
            ? widget.actionText
            : EventsL10n.current.continueAction,
        onCancel: () => Navigator.pop(context),
        onAction: _onAction,
      ),
      builder: _showComment ? _buildCommentStep : _buildConfirmStep,
    );
  }

  VoidCallback? get _onAction {
    if (!_showComment) return () => setState(() => _showComment = true);
    if (widget.commentRequired && _controller.text.trim().isEmpty) return null;
    return () => Navigator.pop(context, _controller.text);
  }

  Widget _buildConfirmStep(BuildContext context) {
    return Text(
      widget.description,
      style: AppTextStyles.of(
        context,
      ).bodyMedium.copyWith(color: AppColors.of(context).textSecondary),
    );
  }

  Widget _buildCommentStep(BuildContext context) {
    return AppTextField(
      controller: _controller,
      focusNode: _focus.nodeFor(_commentFieldId),
      maxLines: 3,
      maxLength: 500,
      onChanged: (_) => setState(() {}),
    );
  }
}
