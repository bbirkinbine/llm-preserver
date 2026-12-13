"""Produced artifacts: models the owner made, admitted beside hub models (spec 0036).

ADR 0006 follow-on 1, first half. A produced id is ``@NAMESPACE/NAME``;
each admission is an immutable version under
``models/@NAMESPACE/NAME/v<N>/`` holding the outputs, a model record,
and ``recipe/recipe.json``, which says how the outputs were made. The
tool never produces anything (ADR 0006 rule 8): ``admit`` checks the
recipe, then copies, hashes, locks and records outputs that already
exist.

Modules: :mod:`.ids` (the id and version directories), :mod:`.recipe`
(the recipe file), :mod:`.stored_copies` (the copies a recipe stores),
:mod:`.request` (the request and result), :mod:`.checks`,
:mod:`.recipe_checks`, :mod:`.input_checks` and :mod:`.chain_inputs`
(every check, collected; :mod:`.checked_input` is what an input check
yields), :mod:`.existing` (versions with the same
recipe content, and leftover staging), :mod:`.match` (identical
re-admission, decided before anything is copied), :mod:`.stage`
(assembling a version in staging and renaming it in),
:mod:`.version_record` (the version's record), :mod:`.admit` (the
command's core), :mod:`.marker` (archive marker 4).
"""
