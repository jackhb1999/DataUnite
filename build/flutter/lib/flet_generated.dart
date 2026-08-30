// GENERATED FILE — do not edit.
//
// All build-time (cookiecutter / jinja) declarations live here so that
// `main.dart` stays plain, editable Dart with no template noise.

import 'dart:convert';

import 'package:flet/flet.dart';


import 'package:flet_code_editor/flet_code_editor.dart' as flet_code_editor;

import 'package:flet_datatable2/flet_datatable2.dart' as flet_datatable2;




const pythonModuleName = "main";

final hideWindowOnStart =
    bool.tryParse("None".toLowerCase()) ?? false;

const bootScreenName = "flet";

final bootScreenOptions = (jsonDecode(utf8
        .decode(base64Decode("e30=")))
    as Map)
    .cast<String, dynamic>();

List<FletExtension> extensions = [

  flet_code_editor.Extension(),

  flet_datatable2.Extension(),

];
