import 'package:flutter/material.dart';
import 'package:ar_society_app/core/l10n/app_locale.dart';

/// "All wings" or one wing. Null is all wings; nothing is shown when there is only one wing to choose.
class WingFilter extends StatelessWidget {
  final List<String> wings;
  final String? value;
  final ValueChanged<String?> onChanged;
  const WingFilter({super.key, required this.wings, required this.value, required this.onChanged});

  @override
  Widget build(BuildContext context) {
    if (wings.length < 2) return const SizedBox.shrink();
    return DropdownButtonHideUnderline(
      child: DropdownButton<String?>(
        key: const Key('wing-filter'),
        value: value,
        items: [
          DropdownMenuItem<String?>(value: null, child: Text(context.tr('All wings'))),
          for (final w in wings) DropdownMenuItem<String?>(value: w, child: Text(w)),
        ],
        onChanged: onChanged,
      ),
    );
  }
}
