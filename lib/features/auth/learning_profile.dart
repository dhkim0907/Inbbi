class LearningProfile {
  const LearningProfile({this.displayName, this.department, this.grade});

  factory LearningProfile.fromJson(Map<String, dynamic> json) {
    final grade = json['grade'];
    return LearningProfile(
      displayName: _nonEmptyText(json['displayName']),
      department: _nonEmptyText(json['department']),
      grade: grade is int && grade >= 1 && grade <= 9 ? grade : null,
    );
  }

  static final _threeSyllableName = RegExp(r'^[가-힣]{3}$');

  final String? displayName;
  final String? department;
  final int? grade;

  String? get givenName {
    final name = displayName;
    return name != null && _threeSyllableName.hasMatch(name)
        ? name.substring(1)
        : name;
  }

  static String? _nonEmptyText(Object? value) =>
      value is String && value.trim().isNotEmpty ? value.trim() : null;
}
