# Studio apparel combined validation

The clean candidate is `dac5b42e75ad18ac11f09e6f9adafd39ad6f7ab1`, tree `16370e971005395531f4d9ab6235420354832c66`, bundle `7e250aee11c22de1a89c2b23c5acb395b2fafcf3`. It applies scoped ratio compatibility from `53e1764603c5d6bb30c9ebd9917353222b538754` to `058ea75b9a257d9400c0ae01cb7bb0fae6d988fa`. The previous `publish-058` archive preserves the exact 15 inherited failing tests and the independent browser evidence remains separate.

The Studio default uses one original garment image from authenticated Send and permits one separately approved edit. Incorrect or missing sources stop before pricing. The correct image identity, source digest, approved 1:1 geometry and logical attachment ID survive Continue. Legitimate Studio and Product Website presets keep their source scope from the authenticated preset field. Editable notes and unknown preset IDs leave the default source requirement in effect.

Declared 3:4 applies to a single Studio image without an explicit ratio or pixel size. Frame-specific, confirmed multi-image and explicitly unsupported ratio cases retain the existing frame behavior. The shared parser also recognizes a ratio followed by an English sentence period. Only the two declared single-image fallback fixtures changed their expected Studio value.

The scoped suite passed 895 tests and all six independent true HTTP controls passed against a loopback supplier. All previously failing ratio-scope cases were included. No live supplier requests or repository pushes occurred.

```sh
COMFYART_SKIP_NODE_TESTS=1 python -m pytest -q -p no:cacheprovider tests/test_agent_plan_ratio_scope.py tests/test_994_user_aspect_ratio.py tests/test_uploaded_image_source.py tests/test_single_image_source.py tests/test_generated_choice_1100.py tests/test_studio_model_911.py tests/test_studio_model_resume_911.py tests/test_product_packaging_flow.py::test_portrait_studio_and_self_check_match_pinned_sha256
PYTHONPATH="$PWD/tests:$PWD/.." python -m pytest -q -p conftest --asyncio-mode=auto -o asyncio_default_fixture_loop_scope=function "$archive/test_c1_studio_source_template_authority_http.py"
```
