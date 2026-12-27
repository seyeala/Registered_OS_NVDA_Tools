# Bugs found by the live runs

One line for each fault that a live run of the web benchmark showed, newest first. Add a line when a
fault is seen, and the commit and test when it is fixed. Wrong answers are not listed unless a fault
in the code or a prompt caused them.

| Seen in | What went wrong | Status | Test in `tests/unit/test_data_check.py` |
|---|---|---|---|
| 3D runs | The check for low contrast measures the whole picture, so a small model before a plain background always fails it. A `pro` try rendered six times to mend it and ran out of tokens. | Fixed: the finding says what it measures and how much of the picture the objects fill. | `test_a_low_contrast_says_what_it_measures` in `tests/unit/test_media_tools.py` |
| 3D runs | The default light was so even that a plain scene failed the contrast check (0.15 of the 0.2 it asks for). | Fixed: a stronger main light and less light from the sky. | none, measured in Blender |
| 3D runs | Titles seen from behind read backwards in three of nine tries, and no check said so. | Fixed: `render_scene` names such text at once. | `test_text_seen_from_behind_is_named` in `tests/unit/test_media_tools.py` |
| 3D runs | A folder named after a whole job id, 36 signs, was copied wrongly into a report. | Fixed: 16 signs. | `test_a_scene_becomes_a_job_and_its_files` in `tests/unit/test_media_tools.py` |
| 3D runs, second and third round | `pro` failed with nothing when its tokens ran out, in 4 of 6 tries, though pictures and animations were done. The other modes hand in what they have. | Fixed: `pro` does too, and a review that no longer fits the budget does not cost the draft. | `test_pro_hands_in_what_it_has_when_its_budget_runs_low` in `tests/unit/test_patterns.py` |
| 3D runs, third round | A long scene with one bracket too many, or another slip, reached the tool as text and was answered with "should be an object", 12 times in 4 of 12 tries. One `ultra-twice` try (Parthenon) took this for a limit of about 100 objects, spent its budget looking for it and handed in an incomplete temple. | Fixed for every tool: brackets left over behind a complete value are dropped; for any other slip the answer says where it is. | `tests/unit/test_arguments.py` |
| 3D runs, third round | A finished `ultra` try (DNA) failed. Its plan held a step to resize the picture "if a check requires it"; the agent had said why that was not needed, but when the reviewer sent the report back for its length the reason was dropped, and the shorter report failed for the missing step. | Fixed: a reason stays, and the reviewer judges it again. | `test_a_reason_outlasts_a_rejection_about_something_else` in `tests/unit/test_ultra.py` |
| 3D runs, third round | The short folder names above brought a new fault: agents wrote the whole job id in a path and were told "there is no file", in 3 of 12 tries. All went on after one to five calls. | Fixed: the whole id leads to the same folder. | `test_the_whole_id_of_a_job_finds_its_folder` in `tests/unit/test_media_tools.py` |
| 3D runs | `media/still.png` for a file in the media folder was answered with "there is no file". The reviewer of an `ultra` try took this as a missing file and turned down finished work. | Fixed: `media/` in front means the media folder itself, unless it holds a folder of that name. | `test_the_folders_own_name_may_stand_in_front` in `tests/unit/test_media_tools.py` |
| 3D runs | A render that waited, or that a full disk had stopped, was reported as `queued` or `blocked` without a reason. The agents asked again and again, up to 48 times, each time with the whole conversation, until two tries were out of tokens. | Fixed: `render_result` gives the reason and can wait 30 minutes in one call. | `test_a_blocked_job_says_why` in `tests/unit/test_media_tools.py` |
| 3D runs | 3D text was stretched to any size asked for, so labels became blocks nobody could read. | Fixed: letters keep their shape. | `test_letters_keep_their_shape` in `tests/unit/test_media_tools.py` |
| `dd4` | A program call with an argument the tool does not have, twice in a row, ended the whole try. | Fixed: `max_retries: 5` for the web and code tools. | none, a setting |
| `dd4` | `1,8,9` and `1, 8, 9` counted as different answers, which cost a third run. | Fixed. | `tests/unit/test_ultra.py` |
| `dd4` | The queue stood still for 75 seconds after every refusal, most of the time in all. | Fixed: 15 seconds, doubled while refusals go on. | `tests/unit/test_bench_pace.py` |
| `dd4` | Two web tries of `ultra-twice` reached the 2-hour limit of a try, most of it spent waiting in the queue for the endpoint. | Setting changed: 6 hours for a try, for every mode compared. The two lost tries count as failed in `dd4`. | none, a run setting |
| `dd3` | The endpoint ended every answer that took more than about 5 minutes (22 of 139), the cause behind the earlier timeouts too. | Fixed: `stream: true` for the provider. | `tests/unit/test_models.py` |
| `dd3` | On questions without lookups `ultra` planned for 10 to 40 minutes, and nothing checked the answer. | Another flow is tried: ADR-0017. | `tests/unit/test_solve_twice.py` |
| `dd2` | Ten processes that each repeated refused requests every 8 seconds kept the endpoint refusing all of them. | Fixed: `bench/pace.py`, one queue for all, which waits 75 seconds after a refusal. | `tests/unit/test_bench_pace.py` |
| `dd1` | The endpoint refused requests ("429 Too Many Requests") for longer than the 6 retries waited, about 30 seconds, and the tries failed. | Fixed: 40 retries in `config/providers.yaml` here, and fewer runs at once. | none, a setting |
| a review | An answer that crossed the hand-in mark was thrown away; rows a program printed twice with different values, or typed beside it, were lost; large pages could end a task. | Fixed before a measured run. | `tests/unit/test_hand_in.py`, `tests/unit/test_data_check.py` |
| `dc2`, `dc3` | A model request that took over 300 seconds was dropped and begun again until the task failed (4 tries). | Fixed: `timeout_s: 1200` in `config/providers.yaml` here. | none, a setting |
| `dc3` | A plan that was not valid JSON ended the task. | Fixed: a second try, then no plan and a review. | `test_a_plan_that_cannot_be_read_does_not_end_the_task` |
| `dc3` | The second reader spent over an hour of a 2-hour try. | Eased: a table made by a program is checked by a sample of 30 rows. | `test_a_program_makes_the_table_and_a_sample_is_read_again` |
| `dc2` | The planner left out the table for tasks that needed one, so nothing was checked. | Fixed: it is asked about the table once more, by itself. | `test_a_table_the_plan_left_out_is_asked_for_again` |
| replay of `dc1` | An answer given while collecting was shown to the later steps. | Fixed in `bb02c75` | `test_parse_reads_markdown_and_keeps_notes` |
| replay of `dc1` | Rows left out on purpose counted as missing. | Fixed in `bb02c75`, prompt only | `test_rows_can_be_removed_and_missing_ones_added` |
| `dc1` | A plan sent as JSON text failed the task. | Fixed in `591b845` | `test_a_plan_sent_as_text_is_read` |
| `dc1` | The reader got pages without the data first. | Fixed in `591b845` | `test_the_named_sources_are_read_first_and_few_others` |
| `dc1` | A table cut over two parts of a page lost its header. | Fixed in `591b845` | `test_parts_of_one_page_are_read_together`, `test_a_cut_table_keeps_its_header` |
| `dc1` | The worker typed the data into code while collecting it. | Fixed in `591b845`, prompt only | none |
| `dc1` | The worker opened so many pages that the task ran out of its 5 million tokens. | Eased: programs read whole pages, and the agent hands in what it has first. | `tests/unit/test_hand_in.py` |
