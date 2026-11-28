from pathlib import Path
from pydantic import ValidationError
import pytest
from printrelay.config import load, Config

def test_example_is_valid_observe_config():
    config=load(str(Path(__file__).parents[2]/'config/example.yaml'))
    assert config.mode=='observe'
    assert config.exhausts[0].driver=='mock'

def test_observe_mode_accepts_no_registered_devices():
    config=load(str(Path(__file__).parents[2]/'config/example.yaml')).model_dump()
    config['printers']=[]
    config['exhausts']=[]
    config['indicators']=[]
    assert Config.model_validate(config).printers == []

def test_mock_cannot_be_armed():
    config=load(str(Path(__file__).parents[2]/'config/example.yaml')).model_dump()
    config['mode']='armed'
    with pytest.raises(ValidationError): Config.model_validate(config)

def test_armed_tasmota_requires_confirmed_topic():
    config=load(str(Path(__file__).parents[2]/'config/example.yaml')).model_dump()
    config['mode']='armed'
    config['printers'][0]['serial']='synthetic-serial'
    config['exhausts'][0]['driver']='tasmota_mqtt'
    with pytest.raises(ValidationError): Config.model_validate(config)
