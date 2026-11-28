from pathlib import Path
from pydantic import ValidationError
import pytest
from printrelay.config import load, Config

def test_example_is_valid_observe_config():
    config=load(str(Path(__file__).parents[2]/'config/example.yaml'))
    assert config.mode=='observe'
    assert config.exhausts[0].driver=='mock'

def test_mock_cannot_be_armed():
    config=load(str(Path(__file__).parents[2]/'config/example.yaml')).model_dump()
    config['mode']='armed'
    with pytest.raises(ValidationError): Config.model_validate(config)
