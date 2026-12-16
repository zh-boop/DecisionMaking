from setuptools import setup

package_name = 'perception_action_loop'

setup(
    name=package_name,
    version='0.0.0',
    packages=[package_name],
    data_files=[
        ('share/ament_index/resource_index/packages',
            ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='lucita',
    maintainer_email='lucita@example.com',
    description='T03 perception-action loop for the final project',
    license='Apache-2.0',
    tests_require=['pytest'],
    entry_points={
        'console_scripts': [
            'perception_node = perception_action_loop.perception_node:main',
            'camera_perception_node = perception_action_loop.camera_perception_node:main',
            'pointing_node = perception_action_loop.pointing_node:main',
            'grasp_node = perception_action_loop.grasp_node:main',
            'grasp_action_node = perception_action_loop.grasp_action_node:main',
            'moveit_grasp_node = perception_action_loop.moveit_grasp_node:main',
        ],
    },
)
