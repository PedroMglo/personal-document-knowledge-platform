"""Durable GPU responses for one immutable, private index delivery."""

import json
import os
import stat
from dataclasses import asdict
from pathlib import Path
from tempfile import NamedTemporaryFile

from pdkp_ai.model_policy import MODELS, input_digest
from pdkp_ai.private_gateway import MAX_REPLY_BYTES, GPUReceipt


class IndexProgress:
    def __init__(self, directory):
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = directory.lstat()
        if (directory.resolve() != directory or not stat.S_ISDIR(info.st_mode)
                or info.st_uid != os.geteuid() or info.st_mode & 0o077):
            raise ValueError("Index progress requires a private delivery directory")
        self.directory = directory

    def read(self, request):
        checksum = input_digest(request)
        path = self.directory / f"{checksum}.json"
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            return None
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
                raise ValueError("The GPU checkpoint has unsafe file permissions")
            raw = stream.read(MAX_REPLY_BYTES + 1)
        if len(raw) > MAX_REPLY_BYTES:
            return None
        try:
            saved = json.loads(raw)
            value = saved["response"]
            proof = GPUReceipt(**value["proof"])
            output = value["output"]
            if saved["sha256"] != input_digest(value):
                return None
            self.check_proof(request, proof, checksum)
        except (KeyError, TypeError, ValueError):
            return None
        return output, proof

    @staticmethod
    def check_proof(request, proof, checksum):
        model = request["model"]
        if ((proof.input_sha256, proof.model, proof.revision) != (checksum, model, MODELS[model])
                or type(proof.vram_bytes) is not int or proof.vram_bytes < 1):
            raise ValueError("The saved GPU proof does not match the reviewed request")

    def write(self, request, output, proof):
        checksum = input_digest(request)
        self.check_proof(request, proof, checksum)
        value = {"output": output, "proof": asdict(proof)}
        record = json.dumps({"response": value, "sha256": input_digest(value)}, allow_nan=False).encode()
        if len(record) > MAX_REPLY_BYTES:
            raise ValueError("The GPU checkpoint exceeded its size limit")
        with NamedTemporaryFile(dir=self.directory, delete=False) as stream:
            temporary = Path(stream.name)
            try:
                stream.write(record)
                stream.flush()
                os.fsync(stream.fileno())
                os.replace(temporary, self.directory / f"{checksum}.json")
            finally:
                temporary.unlink(missing_ok=True)
        fd = os.open(self.directory, os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
