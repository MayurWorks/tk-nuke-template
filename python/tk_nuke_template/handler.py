# Copyright (c) 2013 Shotgun Software Inc.
#
# CONFIDENTIAL AND PROPRIETARY
#
# This work is provided "AS IS" and subject to the Shotgun Pipeline Toolkit
# Source Code License included in this distribution package. See LICENSE.
# By accessing, using, copying or modifying this work you indicate your
# agreement to the Shotgun Pipeline Toolkit Source Code License. All rights
# not expressly granted therein are reserved by Shotgun Software Inc.

import sgtk
import os
import sys
import threading
import nuke

# standard toolkit logger
logger = sgtk.platform.get_logger(__name__)


class NukeTemplateHandler:
    """
    Main application
    """

    def __init__(self):
        """
        Constructor
        """

        self.app = sgtk.platform.current_bundle()

    def check_for_placeholder(self):
        logger.info("Checking for placeholder node.")
        # Checks if script contains the placeholder node
        placeholder_found = False

        nodes = nuke.allNodes()

        for node in nuke.allNodes("ModifyMetaData"):
            if node.name() == "createTemplatePlaceholder":
                placeholder_found = True

        if placeholder_found:
            # If node is found, initiate template generation
            logger.info("Placeholder node found. Initiating template generation...")
            self.generate_template()
        # An empty script is NOT handled here any more: new shot scripts are
        # built by tk-nuke-projectsettings' ShotBootstrap (department template
        # per Step). Generating here crashed on scripts without Read1 and
        # pre-empted the projectsettings apply for empty scripts.

    def generate_template(self):
        # Script to process nodes
        # nuke.message("Current Context: %s" % self._app.context)
        all_nodes = nuke.allNodes()

        # Creating variable
        write_node = ""

        # Handling for when no viewer node exists
        viewer_node = False

        # Delete unnecessary nodes
        for node in all_nodes:
            if node.Class() == "Group":
                # any Group without the tag knob used to raise KeyError here
                if "isShotGridWriteNode" in node.knobs():
                    write_node = nuke.toNode(node.name())
            if node.name() == "ShotGridWriteNodePlaceholder":
                write_node = nuke.toNode(node.name())
            if node.Class() == "Viewer":
                viewer_node = nuke.toNode(node.name())

            if (
                not node.Class()
                in [
                    "Read",
                    "WriteTank",
                    "Group",
                    "ShotgunWriteNodePlaceholder",
                    "createTemplatePlaceholder",
                    "Merge",
                    "TimeOffset",
                    "Viewer",
                ]
                and not node.name() == "ShotGridWriteNodePlaceholder"
            ):
                nuke.delete(node)

        ### Replacing nodes
        # Calculating ShotGrid template paths
        template_path = self.app.get_template("template_nuke_script")
        current_path = nuke.root().name()
        template_path = template_path.apply_fields(current_path)
        template_path = template_path.replace(os.sep, "/")

        # Pasting template file
        nuke.nodePaste(template_path)
        template = nuke.selectedNodes()

        # Get current location of read node (the Hiero exporter writes the
        # plate as the first Read; don't depend on it being called Read1)
        read_node = nuke.toNode("Read1")
        if read_node is None:
            reads = [n for n in nuke.allNodes("Read") if n not in template]
            read_node = reads[0] if reads else None
        plate_noop = nuke.toNode("plateNoOp")
        if read_node is None or plate_noop is None:
            logger.warning(
                "SX template: no plate Read or no plateNoOp in %s - pasted "
                "template left unwired" % template_path
            )
            self._hand_off_to_projectsettings()
            return
        read_node_x = read_node["xpos"].value()
        read_node_y = read_node["ypos"].value()

        # Get current location of dot
        xplate_no_op = plate_noop["xpos"].value()
        yplate_no_op = plate_noop["ypos"].value()

        # Calculate postion adjustment
        x_difference = xplate_no_op - read_node_x
        y_difference = yplate_no_op - read_node_y

        # Replace pasted nodes
        for node in template:
            x_pos = node["xpos"].value()
            y_pos = node["ypos"].value()
            node["xpos"].setValue(x_pos - x_difference)
            node["ypos"].setValue(y_pos - y_difference + 25)

        ### Reconnecting nodes
        # Connect read node
        plate_noop.setInput(0, read_node)
        nuke.delete(plate_noop)

        # Reposition write node
        write_no_op = nuke.toNode("writeNoOp")
        if write_no_op is None:
            self._hand_off_to_projectsettings()
            return
        x_write_no_op = write_no_op["xpos"].value()
        y_write_no_op = write_no_op["ypos"].value()

        if not write_node == "":
            write_node.setInput(0, write_no_op)
            write_node["xpos"].setValue(x_write_no_op)
            write_node["ypos"].setValue(y_write_no_op)

        nuke.delete(write_no_op)

        # Reposition viewer node
        if viewer_node:
            viewer_node["xpos"].setValue(x_write_no_op)
            viewer_node["ypos"].setValue(y_write_no_op + 200)

        # Unselect all nodes
        for node in nuke.selectedNodes():
            node["selected"].setValue(False)

        self._hand_off_to_projectsettings()
        logger.info("SX template: converted Hiero placeholder script")

    def _hand_off_to_projectsettings(self):
        # Hand off to tk-nuke-projectsettings (if configured in this
        # environment) now that the template has been pasted in and the
        # script is in its final state. tk-nuke-projectsettings's own
        # apply_settings() is also registered on addOnScriptLoad("Root"),
        # the same event that triggers check_for_placeholder() above -
        # relying on that shared callback would make correctness depend
        # on which app happens to register its callback first (i.e. on
        # this env's apps: block ordering), and would let apply_settings()
        # run before this function has finished deleting/replacing nodes
        # and creating the plate Read node, risking that Read node being
        # deleted by the cleanup pass above. Calling it explicitly here,
        # once generate_template() has fully finished, removes both
        # problems regardless of app registration order.
        try:
            projectsettings_app = self.app.engine.apps.get(
                "tk-nuke-projectsettings"
            )
            if projectsettings_app is not None:
                projectsettings_app.handler.apply_settings()
        except Exception:
            logger.warning(
                "tk-nuke-template: tk-nuke-projectsettings.apply_settings() "
                "failed after template generation",
                exc_info=True,
            )

    def add_callbacks(self):
        # Add callbacks when changing context
        nuke.addOnScriptLoad(self.check_for_placeholder, nodeClass="Root")

    def remove_callbacks(self):
        nuke.removeOnScriptLoad(self.check_for_placeholder, nodeClass="Root")
