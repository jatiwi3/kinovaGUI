# kinova_control.py

import time
from kortex_api.autogen.messages import Base_pb2

TIMEOUT_DURATION = 20

def _angular_diff(a, b):
    return abs((a - b + 180.0) % 360.0 - 180.0)

def wait_until_joint_position_reached(base, target_deg, pos_tol_deg=1.0,
                                      timeout_s=TIMEOUT_DURATION, poll_s=0.05):
    start = time.time()
    while time.time() - start < timeout_s:
        fb = base.GetMeasuredJointAngles()
        current = [j.value for j in fb.joint_angles[:len(target_deg)]]
        if all(_angular_diff(c, t) <= pos_tol_deg for c, t in zip(current, target_deg)):
            return True
        time.sleep(poll_s)
    return False

def create_joint_action_from_angles(joint_values):
    action = Base_pb2.Action()
    ja = action.reach_joint_angles
    for i, angle in enumerate(joint_values, start=1):
        j = ja.joint_angles.joint_angles.add()
        j.joint_identifier = i
        j.value = float(angle)
    return action

def execute_joint_position(base, joint_values, gripper_pos=None):
    action = create_joint_action_from_angles(joint_values)
    base.ExecuteAction(action)
    ok = wait_until_joint_position_reached(base, joint_values)
    if ok and gripper_pos is not None:
        move_gripper(base, gripper_pos)

def move_gripper(base, value):
    gripper_command = Base_pb2.GripperCommand()
    gripper_command.mode = Base_pb2.GRIPPER_POSITION
    finger = gripper_command.gripper.finger.add()
    finger.finger_identifier = 1
    finger.value = value
    base.SendGripperCommand(gripper_command)
    time.sleep(1)

def wait_until_cartesian_pose_reached(base, target_xyzrpy,
                                      pos_tol_m=0.005, ang_tol_deg=2.0,
                                      timeout_s=TIMEOUT_DURATION, poll_s=0.05):
    tx, ty, tz, trx, try_, trz = target_xyzrpy
    start = time.time()

    while time.time() - start < timeout_s:
        p = base.GetMeasuredCartesianPose()

        pos_ok = (
            abs(p.x - tx) <= pos_tol_m and
            abs(p.y - ty) <= pos_tol_m and
            abs(p.z - tz) <= pos_tol_m
        )

        ang_ok = (
            _angular_diff(p.theta_x, trx) <= ang_tol_deg and
            _angular_diff(p.theta_y, try_) <= ang_tol_deg and
            _angular_diff(p.theta_z, trz) <= ang_tol_deg
        )

        if pos_ok and ang_ok:
            return True

        time.sleep(poll_s)

    return False

def create_cartesian_action_from_coords(x, y, z, theta_x, theta_y, theta_z):
    action = Base_pb2.Action()
    cart = action.reach_pose.target_pose
    cart.x = x
    cart.y = y
    cart.z = z
    cart.theta_x = theta_x
    cart.theta_y = theta_y
    cart.theta_z = theta_z
    return action

def execute_cartesian_position(base, pos, gripper_pos=None):
    """
    pos = [x, y, z, theta_x, theta_y, theta_z]
    gripper_pos: wenn None -> Greifer bleibt unverändert
    """
    x, y, z, rx, ry, rz = pos

    action = create_cartesian_action_from_coords(x, y, z, rx, ry, rz)
    base.ExecuteAction(action)

    wait_until_cartesian_pose_reached(base, [x, y, z, rx, ry, rz])

    # ✅ Greifer nur bewegen, wenn explizit gewünscht
    if gripper_pos is not None:
        move_gripper(base, gripper_pos)


def get_measured_cartesian_pose(base):
    pose = base.GetMeasuredCartesianPose()
    return [
        pose.x,
        pose.y,
        pose.z,
        pose.theta_x,
        pose.theta_y,
        pose.theta_z
    ]

def forward_x(base, grip):
    pose = get_measured_cartesian_pose(base)
    pose[0] += 0.19
    pose[2] -= 0.03
    execute_cartesian_position(base, pose, gripper_pos=None)

def back_x(base, grip):
    pose = get_measured_cartesian_pose(base)
    pose[0] -= 0.19
    pose[2] += 0.03
    execute_cartesian_position(base, pose, gripper_pos=None)

def forward_y(base, grip):
    pose = get_measured_cartesian_pose(base)
    pose[1] += 0.23
    pose[2] -= 0.03
    execute_cartesian_position(base, pose, gripper_pos=None)

def back_y(base, grip):
    pose = get_measured_cartesian_pose(base)
    pose[1] -= 0.23
    pose[2] += 0.03
    execute_cartesian_position(base, pose, gripper_pos=None)

def hoch(base, grip):
    pose = get_measured_cartesian_pose(base)
    pose[2] += 0.15
    execute_cartesian_position(base, pose, gripper_pos=None)

def grip(base):
    return 0.81


def release(base):
    return 0.4
