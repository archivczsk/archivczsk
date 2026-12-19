# -*- coding: utf-8 -*-

# I don't know why, but this is really needed
# if _ is not defined, then ContentScreenAdvanced (addons content screen) doesn't work
_ = None

class UpdateInfo(object):
	CHECK_UPDATE_TIMESTAMP = None

	@staticmethod
	def resetDates():
		UpdateInfo.CHECK_UPDATE_TIMESTAMP = None

def preload_native_loader_for_mips():
	# for mips this needs to be loaded as soon as possible, because of kernel bug when initialising FPU
	import platform

	if platform.machine() == "mips":
		from .engine.loader import preload_native_loader
		preload_native_loader()
		del preload_native_loader

preload_native_loader_for_mips()
